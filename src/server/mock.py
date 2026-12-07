"""离线 Mock：无凭证时让本地开发、测试和 UI 联调可跑通。数据为虚构示例，仅用于开发。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

_Y = lambda y: int(time.mktime((y, 6, 1, 0, 0, 0, 0, 0, 0)))  # noqa: E731

_ZH: List[Dict[str, Any]] = [
    ("35岁程序员转行已经没有出路，只能被优化", 2019, 3200, 2, "过了35岁企业几乎不再招聘程序员，转行只会从零开始，基本没有出路。"),
    ("35岁不是终点：技术管理与架构岗位需求稳定", 2023, 2100, 3, "多数公司对资深工程师的需求仍然稳定，架构师和技术管理岗位的招聘年龄上限普遍放宽到40岁。"),
    ("AI时代初级程序员岗位被压缩，经验价值上升", 2025, 1800, 3, "AI编码工具让初级岗位减少约三成，而具备系统设计能力的资深工程师更抢手。"),
    ("转行做产品经理只需三个月，薪资不降", 2020, 900, 1, "三个月自学转产品经理很容易，薪资能够保持不变，完全没有门槛。"),
    ("程序员转行的真实数据：多数人最终留在行业内", 2024, 1500, 4, "调查显示超过七成的资深开发者在40岁后仍留在技术相关岗位，彻底转行的比例不足一成。"),
    ("考公考编是35岁程序员最稳的出路", 2022, 1200, 2, "体制内岗位稳定，但年龄限制普遍在35岁以内，多数岗位对35岁以上并不开放。"),
    ("自由职业与远程工作成为新选择", 2024, 700, 2, "远程接单与独立开发让部分资深程序员摆脱年龄焦虑，但收入波动较大。"),
]


def _url(i: int, kind: str) -> str:
    if kind == "Answer":
        return "https://www.zhihu.com/answer/%d?utm_source=mock" % (1000 + i)
    return "https://news.example.com/a/%d" % (1000 + i)  # 外部证据必须是非知乎域名


def _item(i: int, row, kind: str = "Answer") -> Dict[str, Any]:
    title, year, votes, auth, text = row
    return {"Title": title, "ContentType": kind, "ContentID": "%s%d" % (kind[0], 1000 + i),
            "ContentText": text, "Url": _url(i, kind),
            "CommentCount": votes // 20, "VoteUpCount": votes, "AuthorName": "示例用户%d" % (i + 1),
            "AuthorityLevel": str(auth), "EditTime": _Y(year),
            "CommentInfoList": [{"Content": "说得有道理"}]}


_EVID = [
    ("国家统计局：信息技术行业从业者年龄结构报告", 2024, 0, 4, "报告显示，2023年软件和信息技术服务业从业人员中40岁及以上占比约18%，较五年前上升明显，资深岗位需求保持稳定。"),
    ("某招聘平台：2025年程序员岗位年龄要求调研", 2025, 0, 3, "调研发现架构师与技术管理岗位的招聘年龄上限普遍放宽到40至45岁，初级开发岗位需求同比下降。"),
    ("考公年龄限制政策解读", 2023, 0, 3, "多数公务员岗位报考年龄上限为35周岁，部分岗位放宽至40周岁，事业单位另有规定。"),
]


def zhihu(path: str, params: Dict[str, Any]) -> dict:
    if path.endswith("zhihu_search"):
        return {"HasMore": False, "Items": [_item(i, r) for i, r in enumerate(_ZH)]}
    if path.endswith("global_search"):
        return {"HasMore": False, "Items": [_item(100 + i, r, "Article") for i, r in enumerate(_EVID)]}
    if path.endswith("hot_list"):
        return {"Total": 3, "Items": [
            {"Title": "35岁程序员转行还有出路吗？", "Url": "https://www.zhihu.com/question/1", "Summary": "", "ThumbnailUrl": ""},
            {"Title": "AI 会取代初级程序员吗？", "Url": "https://www.zhihu.com/question/2", "Summary": "", "ThumbnailUrl": ""},
            {"Title": "考公还是进大厂？", "Url": "https://www.zhihu.com/question/3", "Summary": "", "ThumbnailUrl": ""}]}
    if path.endswith("question_answers"):
        return {"Items": [
            {"ContentToken": "qa9001", "Url": "https://www.zhihu.com/answer/9001?utm_source=mock", "ContentType": "Answer",
             "Summary": "从一线招聘数据看，35岁以上架构师与技术负责人岗位需求依然稳定，关键在于系统设计经验。"},
            {"ContentToken": "qa9002", "Url": "https://www.zhihu.com/answer/9002?utm_source=mock", "ContentType": "Answer",
             "Summary": "很多转行帖忽略了年龄门槛和成本，公务员一般岗位限制35岁但应届硕博及部分地区有所放宽。"},
        ]}
    return {"Items": []}


def llm(task: str, p: Dict[str, Any]) -> Dict[str, Any]:
    if task == "plan":
        t = p["topic"]
        return {"topic": t, "queries": [t, t + " 真实数据", t + " 争议"], "time_sensitive": True}
    if task == "stance":
        ids = {a["title"]: a["id"] for a in p["answers"]}

        def sid(prefix):
            return [v for k, v in ids.items() if k.startswith(prefix)]
        roles = {v: "layperson" for v in ids.values()}
        for v in sid("程序员转行的真实数据"):
            roles[v] = "scholar"
        for v in sid("35岁不是终点"):
            roles[v] = "practitioner"
        return {"roles": roles, "stances": [
            {"id": "a", "label": "悲观：出路很窄", "summary": "年龄是硬门槛，转行代价高",
             "claims": [{"text": "过了35岁企业几乎不再招聘程序员", "kind": "fact", "time_sensitive": True, "source_ids": sid("35岁程序员转行已经")},
                        {"text": "三个月转产品经理且薪资不降", "kind": "fact", "source_ids": sid("转行做产品经理")},
                        {"text": "到了35岁转行只会焦虑，没有人能幸免", "kind": "emotion", "source_ids": sid("35岁程序员转行已经")}]},
            {"id": "b", "label": "乐观：资深岗位稳定", "summary": "经验在AI时代更值钱",
             "claims": [{"text": "架构师和技术管理岗位的招聘年龄上限放宽到40岁", "kind": "fact", "time_sensitive": True, "source_ids": sid("35岁不是终点") + sid("AI时代")},
                        {"text": "超过七成资深开发者40岁后仍留在技术岗位", "kind": "fact", "source_ids": sid("程序员转行的真实数据")},
                        {"text": "未来五年初级岗位会继续萎缩", "kind": "prediction", "source_ids": sid("AI时代")}]},
            {"id": "c", "label": "体制与自由职业", "summary": "换赛道求稳或求自由",
             "claims": [{"text": "多数公务员岗位报考年龄上限为35周岁", "kind": "fact", "source_ids": sid("考公考编") + sid("自由职业")},
                        {"text": "远程接单比上班更适合资深程序员", "kind": "opinion", "source_ids": sid("自由职业")}]},
        ]}
    if task == "review":
        return {"why": "mock", "relation": "contradicts"}
    if task in ("advocate", "skeptic", "judge"):
        c = p["claim"]
        ev = p["evidence"]

        def find(key):
            """返回 (证据下标, 句子编号)：在带编号的句子里找包含关键词的那句。"""
            for e in ev:
                for k, t in e["sentences"].items():
                    if key in t:
                        return e["index"], int(k)
            return None, None

        def pick(key):
            i, k = find(key)
            return {"evidence_index": i, "sentence_ids": [] if k is None else [k], "note": "mock"}
        none = {"evidence_index": None, "sentence_ids": [], "note": ""}
        if "不再招聘" in c:
            if task == "advocate":
                return none
            if task == "skeptic":
                return pick("招聘年龄上限普遍放宽")
            return dict(pick("招聘年龄上限普遍放宽"), verdict="refuted", reason="最新调研显示资深岗位年龄上限已放宽")
        if "公务员" in c:
            if task == "advocate":
                return pick("报考年龄上限为35周岁")
            if task == "skeptic":
                return none
            return dict(pick("报考年龄上限为35周岁"), verdict="supported", reason="政策解读与论断一致")
        if "三个月" in c:
            if task == "judge":
                return {"verdict": "unknown", "reason": "无直接证据"}
            return none
        if task == "judge":
            if "七成" in c:  # 故意选一个不存在的句子编号，检验引用核对会把它降级
                return {"verdict": "supported", "reason": "官方统计明确支持", "evidence_index": 0, "sentence_ids": [99]}
            return dict(pick("资深岗位需求保持稳定"), verdict="supported", reason="统计报告支持")
        return pick("资深岗位需求保持稳定")
    if task == "fav_profile":
        out = []
        for it in p["items"]:
            n = it["i"]
            out.append({"i": n, "topic": ["考公", "AI", "新能源车", "理财"][n % 4], "time_sensitive": n % 3 == 0,
                        "claim": "多数公务员岗位报考年龄上限为35周岁" if n % 3 == 0 else "", "query": "公务员 报考年龄 35",
                        "thin": len(it.get("summary", "")) < 30})
        return {"items": out}
    if task == "audit_extract":
        t = p["text"]
        a = "多数公务员岗位报考年龄上限为35周岁"
        b = "35岁以上程序员几乎找不到工作"
        return {"title": "程序员转行与考公", "claims": [
            {"text": a, "kind": "fact", "query": "公务员 报考年龄 35", "quote": a if a in t else ""},
            {"text": b, "kind": "fact", "time_sensitive": True, "query": "35岁 程序员 就业", "quote": b if b in t else ""},
            {"text": "这是最好的选择", "kind": "opinion", "quote": ""}]}
    if task == "rewrite":
        return {"text": "据" + p["evidence_title"] + "，" + p["evidence_quote"][:60]}
    if task == "audit_conclude":
        return {"headline": "2 条事实论断中 1 条有据可查", "bullets": ["为未找到出处的论断补充来源", "注意标注数据时间"]}
    if task == "rank":
        return {"topics": [{"title": h["title"], "why": "mock"} for h in p["hot"][:p["N"]]]}
    if task == "premise":
        return {"has_conditions": False, "prompt": "按你的情况检验", "dimensions": [], "rules": []}
    if task == "conclude":
        return {"headline": "「35岁危机」被夸大：资深岗位稳定，但转行并不轻松",
                "bullets": ["悲观论断多来自2019-2020年，已被新数据削弱", "技术管理与架构方向需求稳定", "考公有硬性年龄限制，需提前规划"]}
    raise ValueError(task)


def zhida_answer(question: str) -> str:
    return "多数公务员岗位报考年龄上限为35周岁。35岁以上程序员几乎找不到工作。这是最好的选择，建议大家都试试。"
