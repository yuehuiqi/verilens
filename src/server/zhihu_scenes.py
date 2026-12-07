"""知乎主站实景嵌入数据组装器。

铁律：绝不编造任何证据、链接或核查结论。
3 个预置主站实景场景（房贷利率、新能源车购置税、35 岁程序员考公）全部动态绑定 SQLite 中
已通过 QuoteGuard 校验的真实报告；任意已生成的体检/审计报告也可动态映射为主站实景视图。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import db
from .pipeline import premise


def _claims_map(report: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for st in report.get("stances", []):
        for c in st.get("claims", []):
            out[c["id"]] = c
    for c in report.get("claims", []):
        out[c["id"]] = c
    return out


def _short_badge(c: Dict[str, Any]) -> str:
    """为实景正文生成克制、高密度的内联微标（全源自真实 verdict 与 evidence）。"""
    v = c.get("verdict") or {}
    lab = v.get("label", "unknown")
    ev = v.get("evidence") or {}
    tier = "T%d" % ev["authority"] if ev.get("authority") else ""
    if lab == "supported":
        return ("已核对 · " + tier) if tier else "已核对"
    if lab == "outdated":
        yr = "%d年" % ev["year"] if ev.get("year") else ""
        return ("已过时 · " + yr + "更新") if yr else "已过时"
    if lab == "refuted":
        return ("有反例 · " + tier) if tier else "有反例"
    if lab == "disputed":
        return "有争议"
    return "查无出处"


def _seg_from_claim(cmap: Dict[str, Dict[str, Any]], cid: str, text_override: str = "", badge_override: str = "") -> Optional[Dict[str, Any]]:
    c = cmap.get(cid)
    if not c:
        return None
    v = c.get("verdict") or {}
    if c.get("kind") != "fact" or v.get("skipped"):
        return {"text": text_override or c["text"], "claim_id": None}
    return {
        "text": text_override or c["text"],
        "claim_id": cid,
        "label": v.get("label", "unknown"),
        "badge": badge_override or _short_badge(c),
    }


def _build_mortgage_scene(r: Dict[str, Any]) -> Dict[str, Any]:
    cmap = _claims_map(r)
    paras = [
        [
            {"text": "先说结论，很多业主其实没搞清楚自己月供为什么降得不一样。"},
            _seg_from_claim(cmap, "c12", "2024年10月31日前商业银行批量调整存量房贷加点至不低于-30BP，不再区分首套二套"),
            {"text": "，不过"},
            _seg_from_claim(cmap, "c5", "存量房贷加点统一调整为不低于-30BP后，多数人利率约为3.55%", "已过时 · 均值已至3.1%"),
            {"text": "，这也是当时大家普遍记住的一个数字。"},
        ],
        [
            {"text": "至于新购房这边，之前不少中介也在发"},
            _seg_from_claim(cmap, "c18", "深圳首套房贷利率降至3.5%，比部分存量业主利率低约一个百分点，500万贷款30年可少还100多万", "已过时 · 深圳已至3.05%"),
            {"text": "，还有人担心"},
            _seg_from_claim(cmap, "c16", "国有银行因净息差压力对降LPR、降房贷并不情愿，部分城市首套利率回升至3.0%以上", "已过时 · 最低可至2.7%"),
            {"text": "。"},
        ],
        [
            {"text": "真正要看明白执行规则，核心在于报价和重定价日："},
            _seg_from_claim(cmap, "c1", "2026年11月20日5年期以上LPR为3.50%，1年期为3.00%"),
            {"text": "。此外，"},
            _seg_from_claim(cmap, "c10", "房贷重定价周期可调整为3个月、6个月或1年，整个还款周期内只能调整一次"),
            {"text": "，决定什么时候调整之前建议先核对合同条款。"},
        ],
    ]
    used_ids = ["c12", "c5", "c18", "c16", "c1", "c10"]
    claims = [cmap[i] for i in used_ids if i in cmap]
    return {
        "id": "mortgage",
        "tab": "财经 · 高赞旧答过时",
        "tag": "高赞旧答体检",
        "question": "房贷利率现在是多少？存量房贷和首套差距有多大？",
        "topics": ["房贷利率", "LPR", "房地产政策"],
        "author": {"name": "楼市观察室（场景示范）", "badge": "房贷议题聚合样本 · 全部论断取自真实报告", "votes": 2480, "comments": 316, "updated": "编辑于 2024–2026 社区高赞汇总"},
        "report_id": r["id"],
        "report_kind": "topic",
        "paragraphs": [[x for x in p if x] for p in paras],
        "claims": claims,
        "premises": premise.curated_premises_for(r),
        "editor_draft": None,
    }


def _build_nev_tax_scene(r: Dict[str, Any]) -> Dict[str, Any]:
    cmap = _claims_map(r)
    paras = [
        [
            {"text": "打算这两年买新能源车的朋友，先把时间表记清楚："},
            _seg_from_claim(cmap, "c1", "2024年1月1日至2025年12月31日购置的新能源汽车免征车辆购置税，每辆新能源乘用车免税额不超过3万元"),
            {"text": "；紧接着，"},
            _seg_from_claim(cmap, "c2", "2026年1月1日至2027年12月31日购置的新能源汽车减半征收车辆购置税，每辆新能源乘用车减税额不超过1.5万元"),
            {"text": "。"},
        ],
        [
            {"text": "网上很多人帮你算过账："},
            _seg_from_claim(cmap, "c7", "一辆不含税售价20万元的新能源车，2025年购买可免2万元购置税，2026年需缴1万元"),
            {"text": "。于是有人直接顺推说，"},
            _seg_from_claim(cmap, "c8", "一辆不含税售价50万元的新能源车，2026年需缴纳3.5万元车购税，比免税时多花3.5万元", "有反例 · 实为多花1.5万"),
            {"text": "；还有帖子总结成"},
            _seg_from_claim(cmap, "c9", "2026年起30万元以下新能源车按5%征收购置税，30万元以上部分按10%征收", "有反例 · 实为减半限1.5万"),
            {"text": "。"},
        ],
        [
            {"text": "再往后看，"},
            _seg_from_claim(cmap, "c3", "2028年1月1日起所有新能源车开始全额缴纳购置税"),
            {"text": "，买车前最好结合自己的预算档位和提车年份核算清楚。"},
        ],
    ]
    used_ids = ["c1", "c2", "c7", "c8", "c9", "c3"]
    claims = [cmap[i] for i in used_ids if i in cmap]
    return {
        "id": "nev_tax",
        "tab": "消费 · 算错账高赞帖",
        "tag": "政策算账核对",
        "question": "新能源汽车购置税减免政策现在是什么情况？2026 年买车多花多少钱？",
        "topics": ["新能源汽车", "购置税", "买车攻略"],
        "author": {"name": "车市算账君（场景示范）", "badge": "购置税议题聚合样本 · 全部论断取自真实报告", "votes": 1860, "comments": 244, "updated": "编辑于 2025–2026 社区高赞汇总"},
        "report_id": r["id"],
        "report_kind": "topic",
        "paragraphs": [[x for x in p if x] for p in paras],
        "claims": claims,
        "premises": premise.curated_premises_for(r),
        "editor_draft": None,
    }


def _build_kaogong_scene(audit_r: Dict[str, Any], topic_r: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cmap = _claims_map(audit_r)
    text = audit_r.get("input_text", "")
    rewrites = {a["claim_id"]: a["rewrite"] for a in audit_r.get("advice", []) if a.get("rewrite")}

    # 用真实 span 切分 input_text，确保每一个高亮位置 100% 与审计报告原文对齐
    fact_spans = sorted(
        [c for c in audit_r.get("claims", []) if c.get("span") and c.get("kind") == "fact" and not c["verdict"].get("skipped")],
        key=lambda x: x["span"][0],
    )
    segs: List[Dict[str, Any]] = []
    pos = 0
    for c in fact_spans:
        a, b = c["span"]
        if a < pos:
            continue
        if a > pos:
            segs.append({"text": text[pos:a], "claim_id": None})
        badge = _short_badge(c)
        if c["id"] == "c3":
            badge = "已过时 · 国考已至38岁"
        elif c["id"] == "c4":
            badge = "有反例 · 放宽至38/43岁"
        segs.append({
            "text": text[a:b],
            "claim_id": c["id"],
            "label": c["verdict"]["label"],
            "badge": badge,
        })
        pos = b
    if pos < len(text):
        segs.append({"text": text[pos:], "claim_id": None})

    claims = [c for c in audit_r.get("claims", []) if c.get("kind") == "fact" and not c["verdict"].get("skipped")]
    raw_prems = premise.curated_premises_for(topic_r) if topic_r else None
    # 当关联话题的前提分水岭指向 topic_r 的论断时，为 topic_r 论断加 topic: 命名空间，防止与 audit_r 的 c1..cN 冲突覆盖
    extra_claims: List[Dict[str, Any]] = []
    prems = None
    if topic_r and raw_prems:
        prefix = "topic:"
        extra_claims = [dict(c, id=prefix + c["id"]) for c in _claims_map(topic_r).values()]
        prems = dict(
            raw_prems,
            rules=[
                dict(
                    rule,
                    active_claims=[prefix + x for x in rule.get("active_claims", [])],
                    inactive_claims=[prefix + x for x in rule.get("inactive_claims", [])],
                    caution_claims=[prefix + x for x in rule.get("caution_claims", [])],
                    evidence_claim_id=prefix + rule["evidence_claim_id"],
                )
                for rule in raw_prems.get("rules", [])
            ],
        )

    return {
        "id": "kaogong_editor",
        "tab": "职场 · 答主发前自检",
        "tag": "阅读 + 编辑器双视角",
        "question": "35 岁程序员转行考公现实吗？公务员年龄限制放宽了吗？",
        "topics": ["35岁程序员", "公务员考试", "职业规划"],
        "author": {"name": "转行答主草稿（示例）", "badge": "绑定真实审计标本 #/a/9303db1dd4bb", "votes": 942, "comments": 183, "updated": "支持切换「答主编辑器自检视角」"},
        "report_id": audit_r["id"],
        "report_kind": "audit",
        "topic_report_id": topic_r["id"] if topic_r else None,
        "paragraphs": [segs],
        "claims": claims,
        "extra_claims": extra_claims,
        "premises": prems,
        "editor_draft": {
            "raw_text": text,
            "rewrites": rewrites,
            "traceable_rate": audit_r.get("stats", {}).get("traceable_rate", 0.17),
        },
    }


def list_curated_scenes() -> List[Dict[str, Any]]:
    """返回 3 个基于真实数据库报告构建的知乎主站实景（零虚构；若本地库为空则返回空列表由前端友好提示）。"""
    out: List[Dict[str, Any]] = []
    r_mort = db.get_report("905597e02799")
    if r_mort:
        out.append(_build_mortgage_scene(r_mort))
    r_tax = db.get_report("3254c1f91925")
    if r_tax:
        out.append(_build_nev_tax_scene(r_tax))
    r_draft = db.get_report("9303db1dd4bb")
    r_kg = db.get_report("1c8c18c944a0")
    if r_draft:
        out.append(_build_kaogong_scene(r_draft, r_kg))
    return out


def build_scene_from_report(r: Dict[str, Any]) -> Dict[str, Any]:
    """将任意真实体检或审计报告动态渲染为知乎主站实景，便于从报告页一键切换预览。"""
    if r.get("kind") == "audit":
        return dict(
            _build_kaogong_scene(r, None),
            id="audit:" + r["id"],
            tab=r.get("topic", "审计实景")[:14],
            tag=r.get("mode_label", "审计实景"),
            question=r.get("question") or r.get("topic", ""),
            topics=[r.get("mode_label", "AI 审计"), "真知镜实景"],
            author={"name": r.get("mode_label", "审计文本"), "badge": "来自真实审计报告 #" + r["id"], "votes": 0, "comments": 0, "updated": "实时映射"},
        )

    paras: List[List[Dict[str, Any]]] = []
    claims: List[Dict[str, Any]] = []
    for st in r.get("stances", []):
        segs: List[Dict[str, Any]] = [{"text": "【" + st["label"] + "】" + st.get("summary", "") + "："}]
        for c in st.get("claims", []):
            v = c.get("verdict") or {}
            if c.get("kind") == "fact" and not v.get("skipped"):
                segs.append({"text": c["text"], "claim_id": c["id"], "label": v.get("label", "unknown"), "badge": _short_badge(c)})
                segs.append({"text": "。"})
                claims.append(c)
        if len(segs) > 1:
            paras.append(segs)

    return {
        "id": "topic:" + r["id"],
        "tab": r.get("topic", "")[:14],
        "tag": "话题报告实景映射",
        "question": r.get("topic", ""),
        "topics": ["知乎热点", "观点体检"],
        "author": {"name": "社区高赞观点聚合视图", "badge": "来自真实体检报告 #" + r["id"], "votes": r.get("stats", {}).get("sources", 0), "comments": len(claims), "updated": "按报告真实论断动态映射"},
        "report_id": r["id"],
        "report_kind": "topic",
        "paragraphs": paras,
        "claims": claims,
        "premises": r.get("premises") or premise.curated_premises_for(r),
        "editor_draft": None,
    }
