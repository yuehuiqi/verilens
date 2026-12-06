"""离线评测用例（不依赖网络与大模型）：MinHash 搬运拦截率、实体不对齐拦截率。
样本为人工构造的合成改写，用来衡量机制本身，不代表真实互联网上的全部洗稿形态。"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List

from .pipeline import independence
from .pipeline.models import JudgeOut
from .pipeline.run import validate_judgement

BASES = [
    "国家统计局发布的数据显示，2023年全国居民人均可支配收入达到39218元，比上年名义增长6.3%，扣除价格因素实际增长6.1%，城镇居民收入增速略高于农村居民。",
    "世界卫生组织指出，成年人每周应至少进行150分钟中等强度的有氧运动，或75分钟高强度运动，并且每周至少两天进行肌肉力量训练，以降低慢性病风险。",
    "中国空间站天宫完成三舱组合体建造后，神舟十五号乘组与神舟十四号乘组在轨实现首次航天员乘组轮换，标志着空间站转入应用与发展阶段。",
    "根据财政部与税务总局公告，对购置日期在2024年1月1日至2025年12月31日的新能源汽车免征车辆购置税，每辆新能源乘用车免税额不超过3万元。",
    "研究人员在《自然》杂志发表论文称，新一代固态电池在实验室条件下能量密度提升约40%，但距离大规模量产仍面临成本与界面稳定性两方面的挑战。",
    "教育部通知明确，义务教育阶段学校要保证学生每天在校内、校外各一小时体育活动时间，并将体育与健康课程纳入学业水平考核的重要内容。",
    "民航局统计显示，2023年全国民航完成旅客运输量6.2亿人次，同比增长146.1%，国内航线客座率恢复至疫情前九成左右，国际航线仍在逐步恢复。",
    "中医药管理部门发布指南称，艾灸与针刺可作为慢性腰痛的辅助治疗手段，但不能替代规范的西医诊断，出现下肢无力等症状应及时就医。",
    "人民银行数据显示，截至2023年末，广义货币供应量余额达292.3万亿元，同比增长9.7%，人民币贷款余额同比增长10.6%，增速保持平稳。",
    "文旅部公布的数据表明，2023年国内旅游总人次48.9亿，同比增长93.3%，国内旅游收入4.91万亿元，各地文旅融合新业态持续涌现。",
]
_SWAP = [("显示", "表明"), ("发布", "公布"), ("明确", "指出"), ("统计", "数据"), ("同比", "较上年同期"), ("称", "表示"), ("实现", "完成")]


def _variants(t: str) -> Dict[str, str]:
    parts = [p for p in t.replace("，", "，\n").split("\n") if p]
    swapped = t
    for a, b in _SWAP:
        swapped = swapped.replace(a, b, 1)
    return {
        "转载加水印": "【转载】" + t + "本文转载自网络，版权归原作者所有，如有侵权请联系删除。",
        "同义词替换": swapped,
        "分句重排": "".join(parts[::-1]) if len(parts) > 2 else t[::-1][:0] + "".join(reversed(parts)),
        "截取前七成": t[: int(len(t) * 0.7)],
        "只剩一半原文再接新内容": t[: int(len(t) * 0.5)] + "我们认为这一趋势值得持续关注，后续还将结合更多案例做进一步的梳理与分析，欢迎读者留言讨论。",
    }


def minhash_check() -> Dict[str, Any]:
    hit = tot = 0
    per: Dict[str, List[int]] = {}
    for b in BASES:
        for name, v in _variants(b).items():
            cl = independence.cluster([b, v])
            ok = int(cl[0] == cl[1])
            hit += ok; tot += 1
            per.setdefault(name, [0, 0]); per[name][0] += ok; per[name][1] += 1
    false_merge = pairs = 0
    for i, j in itertools.combinations(range(len(BASES)), 2):
        cl = independence.cluster([BASES[i], BASES[j]])
        false_merge += int(cl[0] == cl[1]); pairs += 1
    return {"near_dup_caught": "%d/%d" % (hit, tot), "near_dup_rate": round(hit / tot, 3),
            "by_kind": {k: "%d/%d" % tuple(v) for k, v in per.items()},
            "false_merge": "%d/%d" % (false_merge, pairs)}


# (论断, 来源原文, 是否应放行)
ENTITY = [
    ("「老陈记」面馆2023年营业额达到2.8亿元", "上海老陈面馆在2023年营业额达到2.8亿元，成为本地知名连锁品牌。", False),
    ("「Model Y」的续航里程为800公里", "特斯拉Model 3长续航版的续航里程为800公里，位居同级别前列。", False),
    ("《三体》作者刘慈欣获得雨果奖", "《三体》的译者刘宇昆在海外获得多项文学奖项，并受邀参加雨果奖颁奖。", False),
    ("「华为Mate 70」搭载自研麒麟芯片", "华为Mate 60搭载自研麒麟芯片，引发市场关注。", False),
    ("「瑞幸咖啡」在纳斯达克退市后重新上市", "星巴克中国门店数量持续增长，并在多个城市开设新店。", False),
    ("「比亚迪汉」2024年销量突破20万辆", "比亚迪秦2024年销量突破20万辆，位居家用轿车前列。", False),
    ("「小鹏P7」搭载激光雷达", "小鹏G9搭载激光雷达，支持城市领航辅助驾驶。", False),
    ("《流浪地球2》票房超过40亿元", "《流浪地球》票房超过40亿元，是春节档的代表作品。", False),
    ("「老陈记」面馆2023年营业额达到2.8亿元", "上海老陈记面馆在2023年营业额达到2.8亿元，成为本地知名连锁品牌。", True),
    ("「Model Y」的续航里程为800公里", "特斯拉Model Y长续航版的续航里程为800公里。", True),
    ("《三体》作者刘慈欣获得雨果奖", "《三体》作者刘慈欣在2015年获得雨果奖最佳长篇小说奖。", True),
    ("「华为Mate 70」搭载自研麒麟芯片", "华为Mate 70系列搭载自研麒麟芯片。", True),
    ("「瑞幸咖啡」在纳斯达克退市", "瑞幸咖啡于2020年从纳斯达克退市。", True),
    ("「比亚迪汉」2024年销量突破20万辆", "比亚迪汉2024年销量突破20万辆。", True),
    ("「小鹏P7」搭载激光雷达", "小鹏P7部分版本搭载激光雷达。", True),
    ("《流浪地球2》票房超过40亿元", "《流浪地球2》票房超过40亿元。", True),
]


def entity_check() -> Dict[str, Any]:
    blocked = passed = 0
    nb = np_ = 0
    for claim, text, should_pass in ENTITY:
        j = JudgeOut(verdict="supported", reason="x", evidence_index=0, sentence_ids=[0])
        out = validate_judgement(j, [{"text": text}], claim)
        ok = out["verdict"] == "supported"
        if should_pass:
            np_ += 1; passed += int(ok)
        else:
            nb += 1; blocked += int(not ok)
    return {"mismatch_blocked": "%d/%d" % (blocked, nb), "mismatch_rate": round(blocked / nb, 3),
            "match_passed": "%d/%d" % (passed, np_)}
