"""审计台：对一段文字（直答回答 / 任意 AI 回答 / 答主草稿）做论断级核查。
与话题体检共用同一套取证与裁判引擎（verify_stream），引用同样由程序按句取出并核对。"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections import Counter
from typing import Any, AsyncIterator, Dict, List

from .. import llm, zhihu_api
from . import quoteguard
from .models import AuditOut, ConcOut, RewriteOut
from .run import KINDS, VERDICTS, confidence, incomplete, log, verify_stream

MODES = {"zhida": "知乎直答回答", "ai": "AI 回答", "draft": "答前自检", "plain": "普通 AI 回答（无检索、无引用）"}
MAX_TEXT = 3000
MAX_CLAIMS = 14
MAX_VERIFY = 10

EXTRACT_SYS = (
    "你是严谨的事实核查编辑。把输入文本拆成原子论断（最多 14 条），每条是一个独立、可判断真假的陈述，含具体对象/数字/条件。\n"
    "kind：fact(可被公开资料证实或证伪)/opinion(价值判断、建议)/emotion(情绪)/prediction(对未来的预测)；"
    "含年份、数据、政策等易变信息则 time_sensitive=true；query 给出 6-16 字适合搜索引擎核查它的关键词（实体+事件/数字）。\n"
    "quote：必须从原文中逐字复制包含该论断的一句话（不要改写、不要省略），用于在原文里定位。title 用 ≤20 字概括文本主题。")
CONC_SYS = ("你是编辑。根据核查结果写一句话结论 headline(≤40字，如实反映有据/存疑/查不到出处的比例，不夸大、不贬低) "
            "和最多 3 条给作者或读者的建议 bullets（每条≤40字，具体可执行）。")

REWRITE_SYS = (
    "你是严谨的编辑，只做最小改动。给你一条答主草稿里的论断 claim，以及一段已核对过的权威原文 evidence_quote。"
    "请把 claim 改写成一句话（≤80字），使其与原文一致。硬性规则：只能使用 claim 与 evidence_quote 中出现过的事实和数字，"
    "不得引入任何新的数字、日期、名称；语气保持答主原有的风格；不要加解释，不要写成整篇。")
_NUM = re.compile(r"\d+(?:\.\d+)?")

ACTIONS = {
    "refuted": "与可查到的资料相反，建议删除或改写，并附上来源。",
    "outdated": "这条信息可能已经过时，建议更新数据并标注时间。",
    "disputed": "证据互相矛盾，建议改成有条件的说法，并说明分歧。",
    "unknown": "没有找到公开出处，建议补充来源，或改为个人经验的表述。",
}


async def rewrite_for(c: Dict[str, Any]) -> Dict[str, Any] | None:
    """基于已核对的原文给出一句审慎改写。新出现的数字必须来自原文，否则不给建议。"""
    ev = c["verdict"].get("evidence")
    if not ev or not ev.get("quote"):
        return None
    quote = ev["quote"].replace(quoteguard.SEP, "；")
    try:
        out = await llm.chat_json("rewrite", REWRITE_SYS, {"claim": c["text"], "evidence_quote": quote,
                                                           "evidence_title": ev["title"]}, RewriteOut)
    except Exception as e:  # noqa: BLE001
        log.warning("rewrite failed: %r", e)
        return None
    t = (out.text or "").strip()
    if not (6 <= len(t) <= 120) or t == c["text"].strip():
        return None
    allowed = set(_NUM.findall(c["text"] + quote))
    if any(n not in allowed for n in _NUM.findall(t)):
        return None
    return {"text": t, "url": ev["url"], "title": ev["title"], "year": ev.get("year"), "quote": ev["quote"]}


def audit_id(mode: str, text: str) -> str:
    return hashlib.sha1((mode + "\n" + text.strip()).encode()).hexdigest()[:12]


async def run(text: str, mode: str, question: str = "") -> AsyncIterator[Dict[str, Any]]:
    t0 = time.time()
    rich = llm.rich_mode() or llm.config.LLM_MOCK
    source_label = MODES.get(mode, "文字")
    if mode in ("zhida", "plain"):
        question = question.strip()
        yield {"type": "step", "name": "ask", "pct": 4,
               "msg": ("向知乎直答提问：" if mode == "zhida" else "让普通 AI 直接作答：") + question[:30]}
        text = await (zhihu_api.zhida_answer(question) if mode == "zhida" else llm.plain_answer(question))
    text = (text or "").strip()[:MAX_TEXT]
    if len(text) < 30:
        raise RuntimeError("文字太短，至少需要 30 个字")

    yield {"type": "step", "name": "extract", "pct": 14, "msg": "拆解论断，区分事实、观点、情绪、预测"}
    out = await llm.chat_json("audit_extract", EXTRACT_SYS, {"text": text}, AuditOut)
    claims: List[Dict[str, Any]] = []
    for i, c in enumerate(out.claims[:MAX_CLAIMS], 1):
        kind = c.kind if c.kind in KINDS else "fact"
        span = quoteguard.locate(c.quote, text) if c.quote else None
        claims.append({"id": "c%d" % i, "text": c.text, "kind": kind, "time_sensitive": c.time_sensitive,
                       "query": c.query, "span": list(span) if span else None, "sources": [], "verdict": None})
    if not claims:
        raise RuntimeError("没有从文字中提取到可核查的论断")
    for c in claims:
        if c["kind"] != "fact":
            c["verdict"] = {"label": c["kind"], "reason": {"opinion": "价值判断或建议，不适用事实核查",
                            "emotion": "情绪表达，不适用事实核查", "prediction": "对未来的预测，暂无法核查"}[c["kind"]],
                            "evidence": None, "confidence": {"level": "none", "independent": 0, "reasons": []}}
    facts = [c for c in claims if c["kind"] == "fact"]
    picked = facts[:MAX_VERIFY]
    kinds = Counter(c["kind"] for c in claims)
    yield {"type": "step", "name": "extract", "pct": 30,
           "msg": "得到 %d 条论断（事实 %d / 观点 %d / 情绪 %d / 预测 %d）" % (
               len(claims), kinds["fact"], kinds["opinion"], kinds["emotion"], kinds["prediction"])}

    yield {"type": "step", "name": "verify", "pct": 34, "msg": "对 %d 条事实论断全网取证、对抗式裁判" % len(picked)}
    async for ev in verify_stream(picked, rich, base_pct=34, span_pct=52):
        yield ev
    for c in facts:
        if c["verdict"] is None:
            c["verdict"] = {"label": "unknown", "reason": "超出单次核查上限，未纳入", "skipped": True, "evidence": None,
                            "confidence": {"level": "none", "independent": 0, "reasons": []}}

    checked = [c for c in facts if not c["verdict"].get("skipped")]
    cnt = Counter(c["verdict"]["label"] for c in checked)
    traceable = cnt["supported"]
    advice = [{"claim_id": c["id"], "text": c["text"], "label": c["verdict"]["label"],
               "action": ACTIONS[c["verdict"]["label"]]}
              for c in checked if c["verdict"]["label"] in ACTIONS]
    advice.sort(key=lambda a: ["refuted", "outdated", "disputed", "unknown"].index(a["label"]))
    if mode == "draft":
        yield {"type": "step", "name": "rewrite", "pct": 88, "msg": "为过时 / 有反例的句子生成带出处的改写参考"}
        byid = {c["id"]: c for c in claims}
        todo = [x for x in advice if x["label"] in ("outdated", "refuted")]
        res = await asyncio.gather(*[rewrite_for(byid[x["claim_id"]]) for x in todo], return_exceptions=True)
        for x, r in zip(todo, res):
            if isinstance(r, dict):
                x["rewrite"] = r

    yield {"type": "step", "name": "conclude", "pct": 92, "msg": "生成结论"}
    try:
        conc = await llm.chat_json("audit_conclude", CONC_SYS, {
            "mode": source_label, "counts": dict(cnt), "checked": len(checked), "facts": len(facts),
            "claims": [{"text": c["text"], "verdict": c["verdict"]["label"]} for c in checked]}, ConcOut)
    except Exception as e:
        log.warning("audit conclude failed: %r", e)
        conc = ConcOut(headline="%d 条事实论断中 %d 条有据可查" % (len(checked), traceable),
                       bullets=["为查不到出处的论断补充来源", "注意标注数据的时间", "结果由 AI 辅助生成，仅供参考"])
    title = (out.title or text[:20]).strip()
    report = {
        "id": audit_id(mode, question if mode in ("zhida", "plain") else text), "kind": "audit", "mode": mode, "engine": llm.config.ENGINE,
        "mode_label": source_label, "topic": title, "question": question, "input_text": text,
        "created_at": int(time.time()), "claims": claims, "advice": advice,
        "conclusion": {"headline": conc.headline, "bullets": conc.bullets[:3]},
        "stats": {"claims": len(claims), "facts": len(facts), "verified": len(checked), "supported": traceable,
                  "traceable_rate": round(traceable / len(checked), 2) if checked else None,
                  "counts": dict(cnt), "kinds": dict(kinds), "partial": incomplete(checked), "seconds": round(time.time() - t0, 1),
                  "llm": llm.active_names()},
    }
    yield {"type": "done", "pct": 100, "report": report}
