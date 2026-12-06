"""首页精选：python -m server.curate
用当前引擎逐个生成候选话题，按固定规则筛选，每个领域取两篇，共 8 篇；并清理旧引擎留下的话题报告。
规则写死在代码里，避免人工挑好看的：弃权（无法判断）不超过四成、至少一条带原文的过时 / 有反例、判定引用里没有低质来源；最后人工复核引文，排除理由写在 REVIEWED_OUT。"""
from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Dict, List, Tuple

from . import config, db
from .pipeline import run as pipeline
from .pipeline import quoteguard, sources

CANDIDATES: List[Tuple[str, str]] = [
    ("科技", "国产大模型和ChatGPT的差距还有多大"), ("科技", "新能源汽车的智能辅助驾驶安全吗"),
    ("科技", "太空中只能用铅笔，是真的吗？对此你有何了解？"), ("科技", "AI会取代程序员吗"),
    ("财经", "如何看待赛力斯集团11月销量27017辆，同比下降53.51%？"), ("财经", "新能源汽车购置税减免政策现在是什么情况"),
    ("财经", "个人养老金划算吗"), ("财经", "现在是买房还是租房划算"),
    ("职场", "考公年龄限制35岁放宽了吗"), ("职场", "延迟退休政策具体怎么实施"),
    ("职场", "35岁程序员还能找到工作吗"), ("职场", "个税专项附加扣除标准有哪些变化"),
    ("社会", "预制菜该不该进校园"), ("社会", "12306 新增「请不要为我分配静音车厢」选项，此举能减少乘客因乘车环境不同产生的矛盾吗？"),
    ("社会", "高铁上43元哈根达斯、10元矿泉水成常见选择，2元水却要主动询问才能买到，这合理吗？平价商品为何难买？"),
    ("社会", "隔夜菜致癌是真的吗"), ("社会", "电动自行车新国标有哪些变化"), ("社会", "味精吃多了对身体有害吗"),
    ("职场", "灵活就业人员社保怎么交划算"), ("职场", "年终奖离职了还能拿吗"), ("职场", "加班工资到底怎么算"),
    ("科技", "固态电池什么时候能量产"),
    ("社会", "外卖骑手需要缴纳社保吗"), ("社会", "高铁票能随时退吗"), ("社会", "维生素C能预防感冒吗"), ("社会", "驾照自学直考靠谱吗"),
    ("财经", "房贷利率现在是多少"), ("财经", "以旧换新补贴还有吗"), ("职场", "试用期被辞退有赔偿吗"), ("职场", "失业金怎么领能领多久"),
]
# 上首页前人工复核过每条「过时 / 有反例」的引文。判定本身不改，论证站不住的整篇不上首页。
# 以下 5 篇为 r6.1 精选人工复核时排除的真实案例，也直接促成了 r7 引擎新增「有反例」独立复核。
REVIEWED_OUT: Dict[str, str] = {
    "电动自行车新国标有哪些变化": "引文只说约 33% 的火情源于改装电池，理由却写成「均源于」",
    "外卖骑手需要缴纳社保吗": "用一个人的点餐经历反驳整体定价",
    "年终奖离职了还能拿吗": "5 月闭店裁员与 8 月注销并不矛盾",
    "现在是买房还是租房划算": "用 50 城平均租金回报率去反驳「部分城市」，以平均否定个别",
    "高铁上43元哈根达斯、10元矿泉水成常见选择，2元水却要主动询问才能买到，这合理吗？平价商品为何难买？": "引文写的是特产热卖，不足以反驳免税化妆品购买率低",
}
MIN_FLAG_QUOTE = 15  # 「过时 / 有反例」的引文至少这么多字，只有一个日期之类的不算亮点
PER_CATEGORY = 2


def quality(r: Dict[str, Any]) -> Dict[str, Any]:
    cs = [c for s in r["stances"] for c in s["claims"] if c["kind"] == "fact" and not c["verdict"].get("skipped")]
    ev = [c["verdict"]["evidence"] for c in cs if c["verdict"].get("evidence")]
    lab = [c["verdict"]["label"] for c in cs]
    flags = [c for c in cs if c["verdict"]["label"] in ("outdated", "refuted") and c["verdict"].get("evidence")]
    strong = [c for c in flags if c["verdict"]["confidence"]["level"] in ("high", "medium")]
    low = [e["url"] for e in ev if sources.tier(e["url"]) <= 1]
    thin = [c["id"] for c in flags if len(quoteguard.normalize_with_map(c["verdict"]["evidence"]["quote"])[0]) < MIN_FLAG_QUOTE]
    n = len(cs) or 1
    ok = bool(cs) and lab.count("unknown") / n <= 0.4 and bool(flags) and not low and not thin and r["topic"] not in REVIEWED_OUT and not r["stats"]["partial"]
    score = 2 * len(strong) + len(flags) + 2 * ("outdated" in lab) + sum(e["authority"] >= 3 for e in ev) / n - 3 * lab.count("unknown") / n
    return {"ok": ok, "score": round(score, 2), "verified": len(cs), "unknown": lab.count("unknown"),
            "outdated": lab.count("outdated"), "refuted": lab.count("refuted"), "supported": lab.count("supported"), "low_sources": low, "thin_quotes": thin}


async def generate(topic: str) -> None:
    r = db.get_report(pipeline.report_id(topic))
    if r and r.get("engine") == config.ENGINE:
        return
    try:
        async for ev in pipeline.run(topic):
            if ev["type"] == "done":
                db.save_report(ev["report"])
    except Exception as e:  # noqa: BLE001
        print("fail", topic[:30], repr(e)[:120], flush=True)


async def main() -> None:
    if config.ZHIHU_MOCK or config.LLM_MOCK:
        sys.exit("Mock 模式下不生成精选报告")
    ranked: Dict[str, list] = {}
    for cat, topic in CANDIDATES:  # 串行，避免触发知乎并发限制
        await generate(topic)
        r = db.get_report(pipeline.report_id(topic))
        if not r or r.get("engine") != config.ENGINE:
            continue
        q = quality(r)
        print(cat, topic[:26], json.dumps(q, ensure_ascii=False), flush=True)
        if q["ok"]:
            ranked.setdefault(cat, []).append((q["score"], r["id"], topic))
    chosen = [x for c in ranked.values() for x in sorted(c, reverse=True)[:PER_CATEGORY]]
    if len(chosen) < 8:
        rest = sorted((x for c in ranked.values() for x in sorted(c, reverse=True)[PER_CATEGORY:]), reverse=True)
        chosen += rest[:8 - len(chosen)]
    if len(chosen) < 8:
        sys.exit("合格报告只有 %d 篇，保持原有精选不变" % len(chosen))
    ids = {x[1] for x in chosen}
    with db._lock:
        c = db.conn()
        c.execute("UPDATE reports SET featured=0 WHERE featured=1")
        c.executemany("UPDATE reports SET featured=1 WHERE id=?", [(i,) for i in ids])
        old = [i for i, b in c.execute("SELECT id, body FROM reports WHERE featured!=1").fetchall()
               if json.loads(b).get("mode") in (None, "topic") and json.loads(b).get("engine") != config.ENGINE]
        c.executemany("DELETE FROM reports WHERE id=?", [(i,) for i in old])  # 旧引擎的话题报告，部署脚本已有备份
        c.commit()
    print("精选 %d 篇，清理旧报告 %d 份" % (len(ids), len(old)))
    for _, i, t in chosen:
        print(i, t)


if __name__ == "__main__":
    asyncio.run(main())
