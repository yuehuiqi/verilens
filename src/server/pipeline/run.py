"""观点体检流水线 V2：规划 → 检索 → 信源独立性 → 论断分类/立场/身份 → 对抗式取证 → QuoteGuard → 结论。

硬约束（防幻觉）：任何非「无法判断」的核查结论，必须引用真实检索到的证据，
且引用原文必须能被 QuoteGuard 在该证据文本中找到，否则程序强制降级为 unknown。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import time
from collections import Counter, defaultdict
from typing import Any, AsyncIterator, Dict, List, Optional

from .. import llm, zhihu_api
from . import independence, premise, quoteguard, sources
from .models import ConcOut, JudgeOut, PickOut, PlanOut, ReviewOut, StanceOut

log = logging.getLogger("zhenzhijing")
AUTH_FACTOR = {1: 0.7, 2: 1.0, 3: 1.3, 4: 1.6}
ECHO_DISCOUNT = 0.3  # 近似重复来源（回声）的权重折扣
VERDICTS = {"supported", "outdated", "refuted", "disputed", "unknown"}
KINDS = {"fact", "opinion", "emotion", "prediction"}
ROLES = {"practitioner", "scholar", "media", "layperson", "marketing"}
MAX_SOURCES = 16
REVIEWER = "external"  # 复核「有反例」用的模型
SERVICE_DOWN, SEARCH_BUSY = "核查服务暂不可用", "接口繁忙，本条未能取证，可稍后重试"


def incomplete(claims: List[dict]) -> bool:
    """有论断因为服务故障或限流没查成：报告照常展示，但标为不完整，下次访问重跑，不当成定论缓存。"""
    return any(c["verdict"]["reason"] in (SERVICE_DOWN, SEARCH_BUSY) for c in claims if c.get("verdict"))


def report_id(topic: str) -> str:
    return hashlib.sha1(topic.strip().lower().encode()).hexdigest()[:12]


def weight(item: dict) -> float:
    return (math.log1p(max(item["votes"], 0)) + 1.0) * AUTH_FACTOR.get(item["authority"], 1.0)


def year_of(ts: int) -> int:
    return time.gmtime(ts).tm_year if ts > 0 else 0


def _url_key(u: str) -> str:
    return re.sub(r"[?#].*$", "", u or "")


_QUOTED = re.compile(r"[「『《“\"]([^」』》”\"]{2,20})[」』》”\"]")


def named_entities(claim: str) -> List[str]:
    """论断里用引号/书名号标出的专名，引用来源必须出现它们，否则说明说的可能是另一个对象。"""
    return [m.group(1).strip() for m in _QUOTED.finditer(claim or "")]


_JARGON = ((re.compile(r"(?i)\bclaims?\b|(?<![a-z])claims?(?![a-z])"), "该说法"), (re.compile(r"(?i)(?<![a-z])evidence(?:\s*\[?\d+\]?)?(?![a-z])"), "证据"),
           (re.compile(r"(?i)(?<![a-z])(advocate|skeptic)(?![a-z])"), "取证方"),
           (re.compile(r"证据\s*\d{1,2}(?![\d.%年月日条份个])"), "证据"))


def plain_reason(t: str) -> str:
    """判定理由里偶尔漏出提示词字段名，展示前换成中文。只改措辞，不影响判定。"""
    for pat, rep in _JARGON:
        t = pat.sub(rep, t or "")
    return t


def validate_judgement(j: JudgeOut, evidence: List[dict], claim: str = "") -> Dict[str, Any]:
    """证据必附：不合格一律降级为 unknown。返回 {verdict, reason, evidence_index, quote}。
    引用由程序按句子编号从证据原文取出，并再经 QuoteGuard 定位核对。"""
    v = j.verdict if j.verdict in VERDICTS else "unknown"
    down = lambda why: {"verdict": "unknown", "reason": why, "evidence_index": None, "quote": ""}  # noqa: E731
    if v == "unknown":
        return down(plain_reason(j.reason) or "证据不足，无法判断")
    idx = j.evidence_index
    if idx is None or not (0 <= idx < len(evidence)):
        return down("模型未给出有效证据，已降级为无法判断")
    text = evidence[idx]["text"]
    q = quoteguard.quote_from_ids(text, j.sentence_ids)
    if q is None or quoteguard.locate(q, text) is None:
        return down("所选引用无效或无法在来源中核实，已降级为无法判断")
    missing = [e for e in named_entities(claim) if quoteguard.normalize_with_map(e)[0] not in quoteguard.normalize_with_map(text)[0]]
    if missing:
        return down("来源中没有出现「%s」，可能说的不是同一个对象，已降级为无法判断" % missing[0])
    return {"verdict": v, "reason": plain_reason(j.reason), "evidence_index": idx, "quote": q}


def reconcile(a: Dict[str, Any], b: Dict[str, Any]) -> tuple:
    """双模型交叉验证。返回 (采用的判定, 一致性)：agree / single / split。"""
    if a["verdict"] == b["verdict"]:
        return (a if a["evidence_index"] is not None else b), "agree"
    if {a["verdict"], b["verdict"]} == {"outdated", "refuted"}:
        # 两个模型都认为该说法如今不成立，只是归因不同（过时 / 有反例）：方向一致，采用「已过时」
        pick = a if a["verdict"] == "outdated" else b
        return dict(pick, reason=pick["reason"]), "agree"
    if a["verdict"] == "unknown":
        return b, "single"
    if b["verdict"] == "unknown":
        return a, "single"
    merged = dict(a)
    merged.update(verdict="disputed", reason="两个独立模型的判断不一致：" + a["reason"][:80] + " ／ " + b["reason"][:80])
    return merged, "split"


async def judge_once(jin: Dict[str, Any], ev: List[dict], prefer: str = "") -> Dict[str, Any]:
    """裁判一次；若引用被 QuoteGuard 拒绝，带着反馈让模型重选一次（仍无效才降级）。"""
    raw = await llm.chat_json("judge", JUDGE_SYS, jin, JudgeOut, prefer=prefer)
    v = validate_judgement(raw, ev, jin.get("claim", ""))
    if v["verdict"] == "unknown" and raw.verdict in VERDICTS and raw.verdict != "unknown":
        fb = dict(jin, feedback="你上次选择的 evidence_index=%r、sentence_ids=%r 无效或不在原文中。"
                  "evidence_index 必须是 evidence 列表中的 index，sentence_ids 必须是该条 sentences 里存在的编号。"
                  "请重新选择；若确实没有直接证据，输出 unknown。" % (raw.evidence_index, raw.sentence_ids))
        raw = await llm.chat_json("judge", JUDGE_SYS, fb, JudgeOut, prefer=prefer)
        v = validate_judgement(raw, ev, jin.get("claim", ""))
    return v


async def review_refuted(claim: str, j: Dict[str, Any], e: dict) -> Dict[str, Any]:
    """「有反例」的独立复核：引文能不能真的推翻这句话。只会把判定降为「无法判断」，不会改成别的结论。"""
    span = quoteguard.locate(j["quote"], e["text"])
    ex = quoteguard.excerpt(e["text"], span) if span else None
    jin = {"claim": claim, "quote": j["quote"], "context": ex["text"] if ex else "", "source_title": e["title"],
           "source_year": year_of(e["edit_time"]), "judge_reason": j["reason"]}
    try:
        r = await asyncio.wait_for(llm.chat_json("review", REVIEW_SYS, jin, ReviewOut, prefer=REVIEWER), 60)
    except Exception as err:  # noqa: BLE001 复核不可用时保留原判，但可信度降为低并注明
        log.warning("review failed for %r: %r", claim[:30], err)
        return dict(j, review="skipped")
    if r.relation not in REVIEW_WHY:
        return dict(j, review="passed" if r.relation == "contradicts" else "skipped")
    return {"verdict": "unknown", "reason": "初判有反例，复核未通过：%s。" % REVIEW_WHY[r.relation], "evidence_index": None, "quote": "", "review": r.relation}


def _verified_pick(p: PickOut, evidence: List[dict]) -> Optional[Dict[str, Any]]:
    if p.evidence_index is None or not (0 <= p.evidence_index < len(evidence)):
        return None
    text = evidence[p.evidence_index]["text"]
    q = quoteguard.quote_from_ids(text, p.sentence_ids)
    if q is None or quoteguard.locate(q, text) is None:
        return None
    return {"evidence_index": p.evidence_index, "quote": q, "note": p.note}


def confidence(verdict: str, ev_items: List[dict], cited: Optional[dict], agreement: str = "solo") -> Dict[str, Any]:
    """置信度只给定性档位，依据独立信源数 + 引用来源权威度，不输出伪精确百分数。"""
    if verdict == "unknown" or cited is None:
        return {"level": "none", "independent": 0, "reasons": ["没有可核对的证据"]}
    clusters = len({e["cluster"] for e in ev_items}) if ev_items else 0
    reasons = ["独立信源 %d 个" % clusters, "引用来源权威度 %d/4" % cited["authority"]]
    if clusters >= 2 and cited["authority"] >= 3:
        level = "high"
    elif clusters >= 2 or cited["authority"] >= 3:
        level = "medium"
    else:
        level = "low"
    order = ["low", "medium", "high"]
    if agreement == "agree":
        reasons.append("两个独立模型结论一致")
    elif agreement == "single":
        reasons.append("仅一个模型给出结论")
        level = order[min(order.index(level), 1)]
    elif agreement == "split":
        reasons.append("两个模型意见不一致")
        level = "low"
    return {"level": level, "independent": clusters, "reasons": reasons}


PLAN_SYS = "你是研究助理。把用户给的话题改写为 3-4 条适合在知乎检索的不同角度关键词（含争议点、对立说法），并判断话题是否随时间变化很快。"
STANCE_SYS = (
    "你是严谨的观点分析师。输入是若干知乎回答片段（id、标题、正文、赞同数、作者权威度、认证文案 badge、年份）。\n"
    "1) 把回答的核心论断拆成原子论断（陈述句，含具体对象/数字/条件）；每条标注 kind：fact(可被外部资料证实或证伪的事实)/"
    "opinion(价值判断或建议)/emotion(情绪宣泄、焦虑、吐槽)/prediction(对未来的预测)；若含年份、数据、政策等易变信息，time_sensitive=true；并为每条论断给出 query：适合用搜索引擎核查它的 6-16 字关键词（实体+关键事件/数字，不要整句）。\n"
    "2) 按立场聚成 2-4 个立场簇，label≤12 字，summary≤40 字。\n"
    "3) 每条论断列出支撑它的 source_ids（只能用输入中存在的 id），不得编造。\n"
    "4) roles：为每个 source id 判断作者身份 practitioner(从业者/当事人)/scholar(学者研究者)/media(媒体机构)/layperson(普通旁观者)/marketing(营销引流)，依据 badge 与文风。"
)
_PICK_RULE = ("每条 evidence 的 sentences 是带编号的原文句子。你只需给出 evidence_index 和 sentence_ids（1-2 个最关键的句子编号），"
              "不要自己改写或摘录文字。没有合适的就把 evidence_index 置 null、sentence_ids 置空。")
ADVOCATE_SYS = "你是支持方取证员。从 evidence 中找出最能【支持】claim 的一处。" + _PICK_RULE + "note ≤40 字。"
SKEPTIC_SYS = ("你是反驳方取证员。从 evidence 中找出最能【反驳或削弱】claim 的一处（更新的数据、政策变化、反例）。"
               + _PICK_RULE + "note ≤40 字。")
JUDGE_SYS = (
    "你是事实核查裁判。只依据 evidence 判断 claim：supported(有据)/outdated(曾成立但已过时)/refuted(有反例或被证否)/"
    "disputed(证据相互矛盾)/unknown(证据不足)。可参考 advocate、skeptic 提供的已核实引用。"
    "非 unknown 时必须给出 evidence_index 和 sentence_ids（最能支撑结论的 1-2 个句子编号）。"
    "证据必须说的是 claim 里的同一个对象（人名、公司名、店名、产品名、地点、时间必须一致；名字相近但不同的对象不算）；对象对不上就输出 unknown。"
    "没有直接证据就输出 unknown，宁缺毋滥。reason ≤60 字。")
REVIEW_SYS = (
    "你是论证审查员。别人根据 quote 判定 claim「有反例」，请独立审查：假设 quote 全部属实，claim 是否就不可能为真？"
    "judge_reason 只供参考，可能有错。relation 选一个：\n"
    "contradicts：quote 说的是同一对象、同一时间、同一口径，且与 claim 的核心内容直接冲突；claim 是「都、一定、没有、所有」这类绝对说法时，一个符合其范围的反例就算；"
    "claim 含多个部分时，其中一个关键部分（数字、条件、结论）被直接推翻也算。允许用 quote 做简单计算或常识换算得出冲突。\n"
    "absence：只是没有找到支持 claim 的证据，或 quote 没有提到 claim 的内容。\n"
    "average：用平均值、整体情况去否定「部分、有的、个别」，或反过来。\n"
    "single_case：claim 说的是普遍或大多数情况，quote 只是个别人的经历。\n"
    "other_object：对象、人群、地区、年份或统计口径不同。\n"
    "compatible：quote 与 claim 可以同时成立。\n"
    "先在 why 里用一句话（≤50 字）说明依据，再给 relation。")
REVIEW_WHY = {"absence": "来源只是没有提到，不能算反例", "average": "来源说的是整体与个别的不同层面，不能互相否定", "single_case": "来源只是个别经历，不能否定普遍情况",
              "other_object": "来源说的对象、时间或口径与这句话不同", "compatible": "来源的说法与这句话可以同时成立"}
CONC_SYS = "你是编辑。根据立场与核查结果，写一句话结论 headline(≤40字) 和 3 条给读者的使用建议 bullets（每条≤40字，务实、不夸大，不要使用「绝对」「一定」等词）。"


def _evidence_view(ev: List[dict]) -> List[dict]:
    return [{"index": n, "title": e["title"], "year": year_of(e["edit_time"]), "authority": e["authority"],
             "direction": e.get("direction", ""), "n_sentences": len(quoteguard.split_sentences(e["text"])),
             "sentences": {i: t for i, t in enumerate(quoteguard.split_sentences(e["text"]))}}
            for n, e in enumerate(ev)]


async def gather_evidence(claim_text: str, query: str, time_sensitive: bool):
    """正向 + 反向双路检索外部证据（已排除知乎域名）。返回 (证据列表, 是否遇到限流)。"""
    q_sup = (query or claim_text)[:40]
    q_ref = q_sup + " 辟谣 质疑 最新"
    jobs = [zhihu_api.global_search(q_sup, 8), zhihu_api.global_search(q_ref, 8)]
    if time_sensitive:
        jobs.append(zhihu_api.global_search(q_sup, 6, search_db="realtime"))
    res = await asyncio.gather(*jobs, return_exceptions=True)
    seen: Dict[str, dict] = {}
    limited = False
    for dirn, r in zip(["support", "refute", "recent"], res):
        if isinstance(r, Exception):
            limited = limited or isinstance(r, zhihu_api.QuotaError)
            log.warning("evidence search failed (%s): %r", dirn, r)
            continue
        for it in r:
            if len(it["text"]) < 25:
                continue
            t = sources.tier(it["url"])
            if t == 0:  # 购物页、简历站等不能当证据
                continue
            k = _url_key(it["url"])
            if k not in seen:
                it = dict(it)
                it["authority"] = t  # 外部来源的权威度以域名分级为准
                it["direction"] = dirn
                seen[k] = it
    ev = sorted(seen.values(), key=lambda e: (e["authority"], len(e["text"])), reverse=True)[:8]
    if ev:
        ids = independence.cluster([e["text"] for e in ev])
        for e, c in zip(ev, ids):
            e["cluster"] = c
    return ev, limited


async def verify_claim(claim: Dict[str, Any], rich: bool) -> None:
    """对一条事实论断做取证 + 裁判，结果写入 claim['verdict']。"""
    ev, limited = await gather_evidence(claim["text"], claim.get("query", ""), claim["time_sensitive"])
    if not ev:
        claim["verdict"] = {"label": "unknown",
                            "reason": SEARCH_BUSY if limited else "未找到可用的外部证据",
                            "evidence": None,
                            "confidence": confidence("unknown", [], None)}
        return
    view = {"claim": claim["text"], "evidence": _evidence_view(ev)}
    adv = skp = None
    try:
        if rich:
            a, k = await asyncio.gather(
                llm.chat_json("advocate", ADVOCATE_SYS, view, PickOut),
                llm.chat_json("skeptic", SKEPTIC_SYS, view, PickOut), return_exceptions=True)
            adv = _verified_pick(a, ev) if isinstance(a, PickOut) else None
            skp = _verified_pick(k, ev) if isinstance(k, PickOut) else None
        jin = dict(view, advocate=adv, skeptic=skp)
        if llm.dual_mode():
            ra, rb = await asyncio.gather(judge_once(jin, ev, "external"),
                                          asyncio.wait_for(judge_once(jin, ev, "external2"), 45),
                                          return_exceptions=True)
            oks = [x for x in (ra, rb) if isinstance(x, dict)]
            if not oks:
                raise RuntimeError("两个裁判均失败")
            j, agreement = (reconcile(oks[0], oks[1]) if len(oks) == 2 else (oks[0], "solo"))
        else:
            j, agreement = await judge_once(jin, ev), "solo"
        if j["verdict"] == "refuted":
            j = await review_refuted(claim["text"], j, ev[j["evidence_index"]])
    except Exception as e:
        log.warning("judge failed for %r: %r", claim["text"][:30], e)
        j = {"verdict": "unknown", "reason": SERVICE_DOWN, "evidence_index": None, "quote": ""}
        agreement = "solo"
    evd = None
    cited = None
    if j["evidence_index"] is not None:
        e = ev[j["evidence_index"]]
        span = quoteguard.locate(j["quote"], e["text"])
        ex = quoteguard.excerpt(e["text"], span) if span else None
        cited = e
        evd = {"title": e["title"], "url": e["url"], "quote": j["quote"], "year": year_of(e["edit_time"]),
               "authority": e["authority"], "excerpt": ex,
               "folded": [{"title": x["title"], "url": x["url"], "authority": x["authority"]}
                          for x in ev if x is not e and x.get("cluster") == e.get("cluster")]}
    claim["verdict"] = {"label": j["verdict"], "reason": j["reason"], "evidence": evd,
                        "confidence": confidence(j["verdict"], ev, cited, agreement),
                        "agreement": agreement, "review": j.get("review"),
                        "advocate": adv and {"index": adv["evidence_index"], "quote": adv["quote"]},
                        "skeptic": skp and {"index": skp["evidence_index"], "quote": skp["quote"]},
                        "evidence_pool": len(ev), "independent_evidence": len({e2["cluster"] for e2 in ev})}
    if j.get("review") == "passed":
        claim["verdict"]["confidence"]["reasons"].append("已通过反例复核")
    elif j.get("review") == "skipped":
        claim["verdict"]["confidence"].update(level="low")
        claim["verdict"]["confidence"]["reasons"].append("反例复核未完成")
    if evd and claim.get("sources"):
        claim["freshness"] = {"community_year": max(s["year"] for s in claim["sources"]),
                              "evidence_year": evd["year"]}


async def verify_stream(claims: List[Dict[str, Any]], rich: bool, base_pct: int = 52, span_pct: int = 34):
    """并发核查多条论断，每完成一条就产出一个 claim 事件（前端据此逐个盖章）。"""
    q: "asyncio.Queue" = asyncio.Queue()

    async def worker(c: Dict[str, Any]) -> None:
        try:
            await verify_claim(c, rich)
        except Exception as e:  # 单条失败不影响整体
            log.warning("verify crashed: %r", e)
            c["verdict"] = {"label": "unknown", "reason": SERVICE_DOWN, "evidence": None,
                            "confidence": confidence("unknown", [], None)}
        await q.put(c)

    tasks = [asyncio.create_task(worker(c)) for c in claims]
    for k in range(1, len(tasks) + 1):
        c = await q.get()
        yield {"type": "claim", "n": k, "total": len(tasks), "pct": base_pct + int(span_pct * k / max(len(tasks), 1)),
               "claim": {"id": c["id"], "text": c["text"], "kind": c.get("kind", "fact"),
                         "label": c["verdict"]["label"], "reason": c["verdict"]["reason"],
                         "confidence": c["verdict"]["confidence"]["level"],
                         "verdict": c["verdict"], "sources": c.get("sources", []),
                         "freshness": c.get("freshness")}}
    await asyncio.gather(*tasks, return_exceptions=True)


def _norm_qa(it: dict, topic: str) -> dict:
    """将 question_answers 返回的回答摘要规范化为统一信源条目，融入社区检索池。"""
    return {
        "id": "qa:" + str(it.get("id") or it.get("url", "")),
        "title": topic,
        "text": it.get("text", ""),
        "url": it.get("url", ""),
        "type": it.get("type") or "Answer",
        "votes": 80,  # 接口不返回赞同数，按母问题高赞排序给中等基准分
        "comments": 0,
        "author": "母问题回答摘要",
        "authority": 2,
        "badge": "母问题直连",
        "edit_time": 0,
        "top_comments": [],
        "via": "question_answers",
    }


async def run(topic: str, question_url: str = "") -> AsyncIterator[Dict[str, Any]]:
    t0 = time.time()
    topic = topic.strip()
    qurl = zhihu_api.extract_question_url(question_url) or zhihu_api.extract_question_url(topic) or ""
    rich = llm.rich_mode() or llm.config.LLM_MOCK
    yield {"type": "step", "name": "plan", "pct": 4, "msg": "理解话题，规划检索角度"}
    plan = await llm.chat_json("plan", PLAN_SYS, {"topic": topic}, PlanOut)
    queries = [q for q in plan.queries if q.strip()][:4] or [topic]

    yield {"type": "step", "name": "retrieve", "pct": 12,
           "msg": "检索知乎社区观点（%d 个角度%s）" % (len(queries), " + 母问题直连回答" if qurl else "")}
    jobs = [zhihu_api.zhihu_search(q, 10) for q in queries]
    if qurl:
        jobs.append(zhihu_api.question_answers(qurl, 20))
    batches = await asyncio.gather(*jobs, return_exceptions=True)
    search_batches = batches[:-1] if qurl else batches
    qa_batch = batches[-1] if qurl else None

    seen: Dict[str, dict] = {}
    seen_urls: set = set()
    quota_hit = False
    for b in search_batches:
        if isinstance(b, zhihu_api.QuotaError):
            quota_hit = True
        if isinstance(b, Exception):
            continue
        for it in b:
            if len(it["text"]) >= 25:
                uk = _url_key(it.get("url", ""))
                if it["id"] not in seen and (not uk or uk not in seen_urls):
                    seen[it["id"]] = it
                    if uk:
                        seen_urls.add(uk)

    qa_added = 0
    if isinstance(qa_batch, list):
        for raw_qa in qa_batch:
            if len(raw_qa.get("text", "")) < 25:
                continue
            uk = _url_key(raw_qa.get("url", ""))
            if uk and uk in seen_urls:
                continue
            item = _norm_qa(raw_qa, topic)
            seen[item["id"]] = item
            if uk:
                seen_urls.add(uk)
            qa_added += 1
    elif isinstance(qa_batch, Exception):
        log.warning("question_answers failed (%s): %r", qurl, qa_batch)

    if len(seen) < 3:
        raise RuntimeError("额度已用尽，请稍后再试或查看已生成的报告" if quota_hit
                           else "未检索到足够的知乎内容，换个说法试试")
    items = sorted(seen.values(), key=weight, reverse=True)[:MAX_SOURCES]

    # 信源独立性：近似重复的来源并簇，回声折权
    cids = independence.cluster([i["text"] for i in items])
    best: Dict[int, float] = {}
    for it, c in zip(items, cids):
        it["cluster"] = c
        best[c] = max(best.get(c, 0.0), weight(it))
    for n, it in enumerate(items, 1):
        it["sid"] = "s%d" % n
        w = weight(it)
        it["echo"] = w < best[it["cluster"]]
        it["weight"] = round(w * (ECHO_DISCOUNT if it["echo"] else 1.0), 3)
        it["year"] = year_of(it["edit_time"])
    by_sid = {it["sid"]: it for it in items}
    indep = {"sources": len(items), "independent": len(set(cids)),
             "echo": sum(1 for i in items if i["echo"])}
    comm_meta = premise.analyze_community_meta(items)
    yield {"type": "step", "name": "retrieve", "pct": 24,
           "msg": "获得 %d 条来源（独立信源 %d 个，回声 %d 条%s）" % (
               indep["sources"], indep["independent"], indep["echo"],
               "，含母问题直连 %d 条" % qa_added if qa_added else "")}
    yield {"type": "radar", "pct": 26, "independence": indep, "meta": comm_meta, "question_answers": qa_added,
           "samples": [{"sid": i["sid"], "title": i["title"], "author": i["author"], "badge": i["badge"],
                        "votes": i["votes"], "authority": i["authority"], "year": i["year"],
                        "echo": i["echo"], "via": i.get("via", "zhihu_search"), "url": i["url"],
                        "snippet": i["text"][:130]} for i in items[:6]]}

    yield {"type": "step", "name": "stance", "pct": 30, "msg": "拆解论断、分类并聚类立场"}
    stance_in = [{"id": i["sid"], "title": i["title"], "text": i["text"][:450], "votes": i["votes"],
                  "authority": i["authority"], "badge": i["badge"], "year": i["year"]} for i in items]
    so = await llm.chat_json("stance", STANCE_SYS, {"topic": topic, "answers": stance_in}, StanceOut)
    for sid, it in by_sid.items():
        r = so.roles.get(sid, "layperson")
        it["role"] = r if r in ROLES else "layperson"

    stances: List[Dict[str, Any]] = []
    cid = 0
    for si, s in enumerate(so.stances[:4]):
        claims = []
        for c in s.claims[:6]:
            srcs = [by_sid[x] for x in c.source_ids if x in by_sid]
            if not srcs:
                continue
            cid += 1
            kind = c.kind if c.kind in KINDS else "fact"
            claims.append({
                "id": "c%d" % cid, "text": c.text, "kind": kind, "time_sensitive": c.time_sensitive,
                "query": c.query,
                "weight": round(sum(x["weight"] for x in srcs), 3),
                "sources": [{"sid": x["sid"], "title": x["title"], "url": x["url"], "author": x["author"],
                             "badge": x["badge"], "role": x["role"], "echo": x["echo"], "votes": x["votes"],
                             "authority": x["authority"], "year": x["year"], "snippet": x["text"][:160]}
                            for x in srcs],
                "verdict": None})
        if claims:
            stances.append({"id": "st%d" % (si + 1), "label": s.label, "summary": s.summary, "claims": claims,
                            "weight": round(sum(c["weight"] for c in claims), 3)})
    if not stances:
        raise RuntimeError("未能从内容中提炼出可核查的论断")
    total = sum(s["weight"] for s in stances) or 1.0
    for s in stances:
        s["share"] = round(s["weight"] / total, 3)
        s["roles"] = dict(Counter(x["role"] for c in s["claims"] for x in c["sources"]))
    stances.sort(key=lambda s: s["weight"], reverse=True)
    all_claims = [(s["id"], c) for s in stances for c in s["claims"]]
    kinds = Counter(c["kind"] for _, c in all_claims)
    yield {"type": "step", "name": "stance", "pct": 48,
           "msg": "得到 %d 个立场、%d 条论断（事实 %d / 观点 %d / 情绪 %d / 预测 %d）" % (
               len(stances), cid, kinds["fact"], kinds["opinion"], kinds["emotion"], kinds["prediction"])}

    # 非事实论断不进核查，如实标注
    for _, c in all_claims:
        if c["kind"] != "fact":
            c["verdict"] = {"label": c["kind"], "reason": {"opinion": "价值判断或建议，不适用事实核查",
                            "emotion": "情绪表达，不适用事实核查", "prediction": "对未来的预测，暂无法核查"}[c["kind"]],
                            "evidence": None, "confidence": {"level": "none", "independent": 0, "reasons": []}}
    facts = [(sid, c) for sid, c in all_claims if c["kind"] == "fact"]
    picked: List[Dict[str, Any]] = []
    for s in stances:
        fs = [c for c in s["claims"] if c["kind"] == "fact"]
        if fs:
            picked.append(max(fs, key=lambda c: c["weight"]))
    rest = sorted([c for _, c in facts if c not in picked], key=lambda c: c["weight"], reverse=True)
    max_verify = 10 if rich else 7
    picked = (picked + rest)[:max_verify]
    picked_ids = {c["id"] for c in picked}

    # 第 2 阶段早吐料：立刻向前端推送立场分布 + 论断骨架，未核查的事实条目呈「取证中」占位
    yield {"type": "skeleton", "pct": 50, "kinds": dict(kinds), "pending_ids": [c["id"] for c in picked],
           "stances": [{"id": s["id"], "label": s["label"], "summary": s["summary"],
                        "share": s["share"], "roles": s["roles"],
                        "claims": [{"id": c["id"], "text": c["text"], "kind": c["kind"],
                                    "pending": c["id"] in picked_ids,
                                    "skipped": c["kind"] == "fact" and c["id"] not in picked_ids,
                                    "verdict": c["verdict"]} for c in s["claims"]]} for s in stances]}

    yield {"type": "step", "name": "verify", "pct": 52,
           "msg": "对 %d 条事实论断做对抗式取证（%s）" % (len(picked), "支持方 / 反驳方 / 裁判" if rich else "正反双向检索 + 裁判")}

    stance_of = {c["id"]: sid for sid, c in all_claims}
    async for ev in verify_stream(picked, rich):
        ev["stance_id"] = stance_of[ev["claim"]["id"]]
        yield ev
    yield {"type": "step", "name": "verify", "pct": 86, "msg": "取证与裁判完成，引用均已通过原文核对"}

    for _, c in all_claims:
        if c["verdict"] is None:
            c["verdict"] = {"label": "unknown", "reason": "未纳入本次核查（按权重取前几条）", "skipped": True,
                            "evidence": None, "confidence": {"level": "none", "independent": 0, "reasons": []}}

    flags = []
    for sid, c in all_claims:
        lab = c["verdict"]["label"]
        if lab in ("outdated", "refuted"):
            flags.append({"claim_id": c["id"], "stance_id": sid, "text": c["text"], "label": lab,
                          "weight": c["weight"], "reason": c["verdict"]["reason"]})
    flags.sort(key=lambda f: f["weight"], reverse=True)

    yield {"type": "step", "name": "conclude", "pct": 92, "msg": "生成结论卡"}
    summary = [{"stance": s["label"], "share": s["share"],
                "claims": [{"text": c["text"], "verdict": c["verdict"]["label"]}
                           for c in s["claims"] if not c["verdict"].get("skipped")]} for s in stances]
    try:
        conc = await llm.chat_json("conclude", CONC_SYS, {"topic": topic, "stances": summary}, ConcOut)
    except Exception as e:
        log.warning("conclude failed: %r", e)
        conc = ConcOut(headline="共 %d 种主要立场，%d 条论断需谨慎" % (len(stances), len(flags)),
                       bullets=["优先参考标注「有据」的论断", "「过时/有反例」的论断请查看证据", "结果由 AI 辅助生成，仅供参考"])

    checked = [c for _, c in facts if not c["verdict"].get("skipped")]
    unknown = sum(1 for c in checked if c["verdict"]["label"] == "unknown")
    report = {
        "id": report_id(topic), "topic": topic, "created_at": int(time.time()), "mode": "topic", "engine": llm.config.ENGINE,
        "queries": queries, "question_url": qurl, "time_sensitive": plan.time_sensitive,
        "stances": stances, "flags": flags, "independence": indep, "community_meta": comm_meta,
        "kinds": dict(kinds),
        "conclusion": {"headline": conc.headline, "bullets": conc.bullets[:3]},
        "stats": {"sources": len(items), "question_answers": qa_added, "claims": cid, "facts": len(facts),
                  "verified": len(checked), "unknown": unknown, "flagged": len(flags),
                  "seconds": round(time.time() - t0, 1),
                  "partial": quota_hit or incomplete(checked), "debate": "full" if rich else "lite", "llm": llm.active_names()},
    }
    prems = await premise.extract_premises(topic, report)
    if prems:
        report["premises"] = prems
    yield {"type": "done", "pct": 100, "report": report}
