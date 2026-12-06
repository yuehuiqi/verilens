"""我的镜：对授权用户的近期收藏做体检。收藏数据只在本次请求内存中使用，不落盘、不写入报告库。
输出：来源多样性（主题与作者的集中度，仅供参考）、可能过时的收藏、信息不足的收藏（可一键深度体检）。"""
from __future__ import annotations

import math
import time
from collections import Counter
from typing import Any, AsyncIterator, Dict, List

from .. import config, llm, zhihu_api
from .models import FavOut
from .run import log, verify_stream

MAX_ITEMS = 50
MAX_VERIFY = 6
FAV_SYS = ("你是知识库整理助手。输入是用户在知乎收藏的内容（i 序号、title、summary 摘要、year、author）。对每条给出："
           "topic（≤6 字主题）；time_sensitive（内容含数据、政策、价格、版本等会随时间变化的信息）；"
           "claim（若摘要里含具体、可核查的事实，给出一条原子论断≤60 字，否则留空）与 query（6-16 字检索关键词）；"
           "thin（摘要信息太少，无法判断它讲了什么事实时为 true）。")

MOCK_FAVS = [{"Title": "公务员报考条件详解 %d" % i, "Summary": "多数公务员岗位报考年龄上限为35周岁，应届硕博可放宽。" if i % 3 == 0 else "收藏备用",
              "Url": "https://example.com/fav/%d" % i, "CreatedAt": 1600000000 + i * 8000000,
              "Author": {"Name": "作者%d" % (i % 4)}} for i in range(12)]


async def _fetch(token: str) -> List[Dict[str, Any]]:
    if config.OAUTH_MOCK:
        return MOCK_FAVS
    d = await zhihu_api.user_get("/api/v1/user/collections", {"Limit": MAX_ITEMS}, token)
    return d.get("Items") or []


def _diversity(topics: List[str], authors: List[str]) -> Dict[str, Any]:
    n = len(topics)
    cnt = Counter(t for t in topics if t)
    ent = -sum(c / n * math.log(c / n) for c in cnt.values()) if n and cnt else 0.0
    norm = ent / math.log(len(cnt)) if len(cnt) > 1 else 0.0
    top_auth = Counter(authors).most_common(1)
    share = top_auth[0][1] / n if n and top_auth else 0.0
    level = "high" if norm >= 0.75 and share < 0.3 else "low" if norm < 0.45 or share >= 0.5 else "medium"
    return {"level": level, "topics": cnt.most_common(8), "topic_entropy": round(norm, 2),
            "authors": len(set(authors)), "top_author_share": round(share, 2)}


async def run(token: str) -> AsyncIterator[Dict[str, Any]]:
    t0 = time.time()
    yield {"type": "step", "name": "fetch", "pct": 6, "msg": "读取你近期的收藏"}
    raw = await _fetch(token)
    if len(raw) < 3:
        raise RuntimeError("可读取的收藏太少（至少需要 3 条公开可见的收藏）")
    items = []
    for i, it in enumerate(raw[:MAX_ITEMS]):
        ts = int(it.get("CreatedAt") or 0)
        items.append({"i": i, "title": it.get("Title", ""), "summary": (it.get("Summary") or "")[:160], "url": it.get("Url", ""),
                      "year": time.gmtime(ts).tm_year if ts > 0 else 0, "author": (it.get("Author") or {}).get("Name", "")})
    yield {"type": "step", "name": "profile", "pct": 16, "msg": "读到 %d 条收藏，分析主题与可核查事实" % len(items)}
    out = await llm.chat_json("fav_profile", FAV_SYS, {"items": [{k: it[k] for k in ("i", "title", "summary", "year", "author")} for it in items]}, FavOut)
    by_i = {o.i: o for o in out.items}
    for it in items:
        o = by_i.get(it["i"])
        it.update(topic=(o.topic if o else ""), time_sensitive=bool(o and o.time_sensitive), claim=(o.claim if o else ""),
                  query=(o.query if o else ""), thin=bool(o.thin) if o else len(it["summary"]) < 30)
    div = _diversity([it["topic"] for it in items], [it["author"] for it in items if it["author"]])

    cand = [it for it in items if it["claim"]]
    cand.sort(key=lambda it: (not it["time_sensitive"], it["year"] or 9999))
    picked = cand[:MAX_VERIFY]
    claims = [{"id": "f%d" % it["i"], "text": it["claim"], "kind": "fact", "time_sensitive": it["time_sensitive"],
               "query": it["query"], "sources": [], "verdict": None, "_item": it} for it in picked]
    yield {"type": "step", "name": "verify", "pct": 30, "msg": "核对其中 %d 条收藏里的事实是否过时" % len(claims)}
    rich = llm.rich_mode() or config.LLM_MOCK
    async for ev in verify_stream(claims, rich, base_pct=30, span_pct=58):
        yield ev
    alerts = []
    for c in claims:
        v = c["verdict"] or {}
        if v.get("label") in ("outdated", "refuted", "disputed"):
            it = c["_item"]
            e = v.get("evidence")
            alerts.append({"title": it["title"], "url": it["url"], "year": it["year"], "claim": c["text"], "label": v["label"],
                           "reason": v["reason"], "evidence": e and {"title": e["title"], "url": e["url"], "quote": e["quote"]}})
    order = {"outdated": 0, "refuted": 1, "disputed": 2}
    alerts.sort(key=lambda a: order[a["label"]])
    thin = [{"title": it["title"], "url": it["url"]} for it in items if it["thin"]][:10]
    old = sum(1 for it in items if it["year"] and it["year"] <= time.gmtime().tm_year - 2)
    report = {"kind": "mirror", "total": len(items), "diversity": div, "alerts": alerts, "thin": thin,
              "old_share": round(old / len(items), 2), "checked": len(claims),
              "seconds": round(time.time() - t0, 1), "created_at": int(time.time())}
    yield {"type": "done", "pct": 100, "report": report}
