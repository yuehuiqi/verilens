"""前提分水岭（成立条件检验器）+ 社区信源时间集中度元数据统计。

严格防伪原则：
1. 社区时间/权威度分析只输出客观确定性统计，不凭空给账号贴主观标签。
2. 前提分水岭规则必须绑定已通过 QuoteGuard 核对且含真实原文引用的论断 ID；
   纯客观常识、纯谣言或缺乏真实证据支撑的规则会被程序直接丢弃，绝不硬造假选项。
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from .. import llm
from .models import PremiseOut

log = logging.getLogger("zhenzhijing")

PREMISE_SYS = (
    "你是严谨的政策与事实编辑。输入是一个话题和若干已通过原文核对的事实论断（含 id、text、verdict、reason、quote）。\n"
    "请判断：这些已核对的原文证据里，是否存在客观、明确的适用前提/门槛分化（例如车价档位、购车年份、首套/二套、人群学历、岗位类别等），"
    "使得用户在不同现实条件下适用的结论会明显不同？\n"
    "硬性规则：\n"
    "1) 如果是纯客观常识、纯谣言、或单一新闻事件（不存在现实条件分化），必须输出 has_conditions=false 且 dimensions=[]、rules=[]，绝不硬造。\n"
    "2) 只有在原文证据明确支撑时才输出 has_conditions=true：最多 2 个维度（dimensions），每维 2-3 个选项（options）。\n"
    "3) 每条 rule 的 when 对应各维度的 option id，必须覆盖所有维度组合；active_claims / inactive_claims / caution_claims 与 evidence_claim_id "
    "只能填写输入中实际存在且有原文证据的 claim id；headline ≤ 32 字，summary ≤ 70 字，完全忠实于已核对的 quote，不得编造新数字。"
)


def analyze_community_meta(items: List[dict]) -> Dict[str, Any]:
    """对检索到的知乎社区来源做确定性元数据统计（时间跨度、72h 扎堆、低权威集中度、回声占比）。"""
    total = len(items)
    if not total:
        return {"total": 0, "low_auth_count": 0, "low_auth_share": 0.0,
                "year_span": None, "burst": None, "alerts": []}

    echo_count = sum(1 for it in items if it.get("echo"))
    low_auth_count = sum(1 for it in items if int(it.get("authority") or 1) <= 1)
    low_auth_share = round(low_auth_count / total, 2)

    dated = sorted([it for it in items if int(it.get("edit_time") or 0) > 0],
                   key=lambda x: int(x["edit_time"]))
    year_span = None
    if dated:
        ys = [time.gmtime(int(it["edit_time"])).tm_year for it in dated]
        year_span = [min(ys), max(ys)]

    # 滑动窗口检测 72 小时内时间扎堆（仅输出客观统计，不乱扣帽子）
    burst = None
    best_win: List[dict] = []
    window_sec = 72 * 3600
    j = 0
    for i in range(len(dated)):
        ti = int(dated[i]["edit_time"])
        while j < len(dated) and int(dated[j]["edit_time"]) - ti <= window_sec:
            j += 1
        win = dated[i:j]
        if len(win) > len(best_win):
            best_win = win

    if len(best_win) >= 4 and (len(best_win) / total >= 0.4 or len(best_win) >= 5):
        span_h = max(1, round((int(best_win[-1]["edit_time"]) - int(best_win[0]["edit_time"])) / 3600))
        low_in_win = sum(1 for it in best_win if int(it.get("votes") or 0) < 20 or int(it.get("authority") or 1) <= 1)
        echo_in_win = sum(1 for it in best_win if it.get("echo"))
        burst = {
            "count": len(best_win),
            "hours": span_h,
            "low_signal_count": low_in_win,
            "echo_count": echo_in_win,
        }

    alerts: List[str] = []
    if burst and (burst["low_signal_count"] >= 3 or burst["echo_count"] >= 2):
        alerts.append(
            "时间集中度提示：%d 条来源集中在 %d 小时内更新，其中 %d 条为低赞或低权威账号，建议优先核对独立信源。"
            % (burst["count"], burst["hours"], burst["low_signal_count"])
        )
    if total >= 4 and echo_count / total >= 0.25:
        alerts.append(
            "同源回声提示：%d/%d 条来源文本高度近似（MinHash 同源聚类），已自动折减回声权重。"
            % (echo_count, total)
        )
    if year_span and year_span[1] - year_span[0] >= 2:
        now_year = time.gmtime().tm_year
        old_high = [it for it in dated
                    if time.gmtime(int(it["edit_time"])).tm_year <= now_year - 2
                    and int(it.get("votes") or 0) >= 50]
        if old_high:
            alerts.append(
                "时效跨度提示：来源跨越 %d–%d 年，其中 %d 条高赞回答为两年前或更早更新，部分政策与数据可能已变化。"
                % (year_span[0], year_span[1], len(old_high))
            )

    return {
        "total": total,
        "low_auth_count": low_auth_count,
        "low_auth_share": low_auth_share,
        "year_span": year_span,
        "burst": burst,
        "alerts": alerts,
    }


def _claims_by_id(report: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for st in report.get("stances", []):
        for c in st.get("claims", []):
            out[c["id"]] = c
    for c in report.get("claims", []):
        out[c["id"]] = c
    return out


def _has_verified_evidence(c: Optional[Dict[str, Any]]) -> bool:
    if not c:
        return False
    v = c.get("verdict") or {}
    e = v.get("evidence") or {}
    return bool(e.get("quote") and e.get("url"))


def validate_premises(raw: Optional[Dict[str, Any]], report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """硬校验：前提分水岭必须全部引用报告内真实存在的论断 ID，且主依据论断必须具备已核对的原文证据。"""
    if not raw or not isinstance(raw, dict):
        return None
    dims_in = raw.get("dimensions") or []
    rules_in = raw.get("rules") or []
    if not dims_in or not rules_in:
        return None

    by_id = _claims_by_id(report)
    dims = []
    valid_opts: Dict[str, set] = {}
    for d in dims_in[:2]:
        did = str(d.get("id") or "").strip()
        dlab = str(d.get("label") or "").strip()
        opts = []
        seen_o = set()
        for o in (d.get("options") or [])[:3]:
            oid = str(o.get("id") or "").strip()
            olab = str(o.get("label") or "").strip()
            if oid and olab and oid not in seen_o:
                seen_o.add(oid)
                opts.append({"id": oid, "label": olab})
        if did and dlab and len(opts) >= 2:
            dims.append({"id": did, "label": dlab, "options": opts})
            valid_opts[did] = seen_o
    if not dims:
        return None

    rules = []
    for r in rules_in:
        when = r.get("when") or {}
        if not isinstance(when, dict):
            continue
        if not all(k in when and when[k] in valid_opts[k] for k in valid_opts):
            continue
        ev_cid = str(r.get("evidence_claim_id") or "").strip()
        if not _has_verified_evidence(by_id.get(ev_cid)):
            continue
        headline = str(r.get("headline") or "").strip()
        summary = str(r.get("summary") or "").strip()
        if not headline or not summary:
            continue
        active = [cid for cid in (r.get("active_claims") or []) if cid in by_id]
        inactive = [cid for cid in (r.get("inactive_claims") or []) if cid in by_id and cid not in active]
        caution = [cid for cid in (r.get("caution_claims") or []) if cid in by_id]
        if not active and not caution:
            active = [ev_cid]
        rules.append({
            "when": {k: when[k] for k in valid_opts},
            "headline": headline,
            "summary": summary,
            "active_claims": active,
            "inactive_claims": inactive,
            "caution_claims": caution,
            "evidence_claim_id": ev_cid,
        })

    if len(rules) < 2:
        return None
    return {
        "prompt": str(raw.get("prompt") or "按你的情况检验").strip(),
        "note": str(raw.get("note") or "仅基于已通过 QuoteGuard 原文核对的证据提炼成立条件；切换前提 0ms 本地重算。").strip(),
        "dimensions": dims,
        "rules": rules,
    }


# 面向线上 3 篇强条件依赖精选报告的真实前提分水岭（100% 绑定对应报告内已通过 QuoteGuard 核对的论断与原文）
CURATED_PREMISES: Dict[str, Dict[str, Any]] = {
    # 新能源汽车购置税减免政策现在是什么情况
    "3254c1f91925": {
        "prompt": "按你的购车计划检验购置税口径",
        "note": "全部条件均反推自财政部/税务总局及地方政务网已核对原文，点击胶囊 0ms 切换适用结论。",
        "dimensions": [
            {
                "id": "year",
                "label": "计划购车年份",
                "options": [
                    {"id": "2026_2027", "label": "2026–2027 年（减半期）"},
                    {"id": "2028", "label": "2028 年及以后"},
                ],
            },
            {
                "id": "price",
                "label": "不含税车价档位",
                "options": [
                    {"id": "le30", "label": "30 万元及以下（如 20 万）"},
                    {"id": "gt30", "label": "30 万元以上（如 50 万）"},
                ],
            },
        ],
        "rules": [
            {
                "when": {"year": "2026_2027", "price": "le30"},
                "headline": "按 5% 减半征收，未触及 1.5 万减税上限",
                "summary": "2026–2027 年减半征收购置税且减税额上限 1.5 万元；20 万不含税车 2025 年免税、2026 年实缴约 1 万元。",
                "active_claims": ["c2", "c7", "c4"],
                "inactive_claims": ["c3", "c5"],
                "caution_claims": ["c9"],
                "evidence_claim_id": "c2",
            },
            {
                "when": {"year": "2026_2027", "price": "gt30"},
                "headline": "触及 1.5 万减税上限，50 万车实际只多花 1.5 万",
                "summary": "网传「50 万车比免税期多花 3.5 万」算错了账：免税期受 3 万上限约束本就要缴 2 万，2026 年缴 3.5 万，实际净增 1.5 万。",
                "active_claims": ["c2", "c1"],
                "inactive_claims": ["c7", "c3"],
                "caution_claims": ["c8", "c9"],
                "evidence_claim_id": "c8",
            },
            {
                "when": {"year": "2028", "price": "le30"},
                "headline": "2028 年起优惠退出，按 10% 税率全额缴纳",
                "summary": "2026–2027 年减半优惠到期后，2028 年起新能源车大概率恢复 10% 正常税率；同时商用新能源车 2027 年起取消车船税免征。",
                "active_claims": ["c3", "c5"],
                "inactive_claims": ["c1", "c2", "c7"],
                "caution_claims": ["c9"],
                "evidence_claim_id": "c3",
            },
            {
                "when": {"year": "2028", "price": "gt30"},
                "headline": "2028 年起全额 10% 征收，高价车税负显著跳升",
                "summary": "优惠退出恢复 10% 税率后不再享有 1.5 万减免上限；若购置高价新能源车，需按 2026–2027 年减半期与 2028 年全额期分别测算。",
                "active_claims": ["c3", "c4"],
                "inactive_claims": ["c1", "c7"],
                "caution_claims": ["c8", "c9"],
                "evidence_claim_id": "c3",
            },
        ],
    },
    # 房贷利率现在是多少
    "905597e02799": {
        "prompt": "按你的房贷身份检验利率口径",
        "note": "区分存量与新购、以及是否临近重定价日，所引利率与规则均来自人民网、中证网及银行公告原文。",
        "dimensions": [
            {
                "id": "loan",
                "label": "房贷类型",
                "options": [
                    {"id": "existing", "label": "存量房贷业主"},
                    {"id": "new_buy", "label": "新购房首套申请"},
                ],
            },
            {
                "id": "reprice",
                "label": "关注重点",
                "options": [
                    {"id": "level", "label": "当前真实利率水平"},
                    {"id": "cycle", "label": "重定价周期与加点规则"},
                ],
            },
        ],
        "rules": [
            {
                "when": {"loan": "existing", "reprice": "level"},
                "headline": "「多数人 3.55%」已过时，存量均值已降至约 3.1%",
                "summary": "3.55% 是 2024 年 5 年期 LPR 为 3.85% 时的旧数字；最新 2026 年 11 月 5 年期 LPR 为 3.50%，存量加权平均利率约 3.1%。",
                "active_claims": ["c1", "c8", "c12"],
                "inactive_claims": ["c18"],
                "caution_claims": ["c5"],
                "evidence_claim_id": "c5",
            },
            {
                "when": {"loan": "existing", "reprice": "cycle"},
                "headline": "重定价周期可调为 3/6/12 个月，但全周期通常仅限改一次",
                "summary": "2024 年 10 月批量调整统一降加点至不低于 -30BP（不再分首二套）；当加点偏离新发放均值超 30BP 时可向银行申请动态重约。",
                "active_claims": ["c10", "c9", "c12"],
                "inactive_claims": ["c18"],
                "caution_claims": ["c7"],
                "evidence_claim_id": "c10",
            },
            {
                "when": {"loan": "new_buy", "reprice": "level"},
                "headline": "「深圳首套 3.5% / 回升 3 字头」已过时，多城下探 3% 附近",
                "summary": "深圳首套已降至 3.05%，全国新发放个人住房贷款加权平均利率约 3.1%，部分城市优质客户最低可至 2.7%。",
                "active_claims": ["c1"],
                "inactive_claims": ["c8", "c9"],
                "caution_claims": ["c16", "c18"],
                "evidence_claim_id": "c16",
            },
            {
                "when": {"loan": "new_buy", "reprice": "cycle"},
                "headline": "执行利率 = 当期 LPR + 加点，下行期可选较短重定价周期",
                "summary": "最新 5 年期以上 LPR 为 3.50%；选 3 个月/6 个月/1 年重定价周期决定何时享受到后续 LPR 变动，但多数银行规定整个贷款期仅可调整一次。",
                "active_claims": ["c1", "c10"],
                "inactive_claims": ["c8", "c12"],
                "caution_claims": ["c7", "c16"],
                "evidence_claim_id": "c10",
            },
        ],
    },
    # 考公年龄限制35岁放宽了吗
    "1c8c18c944a0": {
        "prompt": "按你的报考身份与岗位检验年龄上限",
        "note": "依据 2026 年度国考公告、云南省考公告及公安机关招录规定原文，不同身份与岗位上限差异显著。",
        "dimensions": [
            {
                "id": "identity",
                "label": "报考者身份",
                "options": [
                    {"id": "general", "label": "社会在职 / 普通本科"},
                    {"id": "grad", "label": "应届硕士 / 博士研究生"},
                ],
            },
            {
                "id": "post",
                "label": "目标岗位类别",
                "options": [
                    {"id": "normal", "label": "一般综合管理岗"},
                    {"id": "special", "label": "警察 / 特警等特殊执法岗"},
                ],
            },
        ],
        "rules": [
            {
                "when": {"identity": "general", "post": "normal"},
                "headline": "国考一般岗已放宽至 38 周岁，打破 35 岁老门槛",
                "summary": "2026 年度国考首次将一般报考者年龄上限由 35 周岁放宽至 38 周岁；部分省份（如山东多地部分岗位）省考亦有放宽。",
                "active_claims": ["c1", "c6", "c5"],
                "inactive_claims": ["c4"],
                "caution_claims": ["c3"],
                "evidence_claim_id": "c1",
            },
            {
                "when": {"identity": "grad", "post": "normal"},
                "headline": "应届硕博国考上限放宽至 43 周岁（基层定向非 45 岁）",
                "summary": "2026 国考及云南等省公告明确应届硕博与乡（镇、街道）定向招录村社区干部上限放宽至 43 周岁，网传「放宽至 45 岁」有反例。",
                "active_claims": ["c1", "c6"],
                "inactive_claims": ["c4"],
                "caution_claims": ["c3"],
                "evidence_claim_id": "c3",
            },
            {
                "when": {"identity": "general", "post": "special"},
                "headline": "警务与特殊执法岗仍严格维持 30 岁 / 25 岁红线",
                "summary": "公安机关等通知明确：地市及以下人民警察一般不超过 30 周岁，公安特警一般不超过 25 周岁，不适用一般岗的 38 岁放宽口径。",
                "active_claims": ["c4"],
                "inactive_claims": ["c1", "c5"],
                "caution_claims": ["c3"],
                "evidence_claim_id": "c4",
            },
            {
                "when": {"identity": "grad", "post": "special"},
                "headline": "应届硕博报考地市以下民警通常上限 35 周岁，特警仍限 25 岁",
                "summary": "警务系统对应届硕博（非在职）及法医职位通常放宽至 35 周岁，低于综合岗 43 岁标准；特警岗位则维持 25 周岁上限。",
                "active_claims": ["c4", "c1"],
                "inactive_claims": ["c5"],
                "caution_claims": ["c3"],
                "evidence_claim_id": "c4",
            },
        ],
    },
}


def curated_premises_for(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw = CURATED_PREMISES.get(report.get("id", ""))
    return validate_premises(raw, report) if raw else None


async def extract_premises(topic: str, report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """对新生成的实时报告按需提炼前提分水岭；纯客观/无条件话题返回 None，严格经 validate_premises 守卫。"""
    curated = curated_premises_for(report)
    if curated:
        return curated
    ev_claims = []
    for c in _claims_by_id(report).values():
        if _has_verified_evidence(c):
            v = c["verdict"]
            ev = v["evidence"]
            ev_claims.append({
                "id": c["id"],
                "text": c["text"],
                "verdict": v["label"],
                "reason": v.get("reason", ""),
                "quote": ev["quote"][:200],
            })
    if len(ev_claims) < 2:
        return None
    try:
        out = await llm.chat_json("premise", PREMISE_SYS, {"topic": topic, "claims": ev_claims[:10]}, PremiseOut)
    except Exception as e:  # noqa: BLE001 增强型模块失败不影响主报告
        log.warning("premise extract failed: %r", e)
        return None
    if not out.has_conditions:
        return None
    return validate_premises(out.model_dump(), report)
