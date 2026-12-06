"""并发与降级演练：对一个本地真实服务发起 N 个并发请求，度量首条结论与整份报告耗时。
用法：python scripts/drill.py http://127.0.0.1:8766 "话题" 5        # 同一话题 5 并发，验证合并
      python scripts/drill.py http://127.0.0.1:8766 "话题1|话题2|…" 5  # 不同话题，验证排队"""
import asyncio
import json
import sys
import time
import urllib.parse

import httpx


async def one(c, base, topic, i, t0):
    first = done = rid = err = None
    queued = False
    async with c.stream("GET", base + "/api/analyze?topic=" + urllib.parse.quote(topic)) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            queued = queued or ev.get("name") == "queue"
            if ev["type"] == "claim" and first is None:
                first = round(time.time() - t0, 1)
            if ev["type"] == "done":
                done, rid = round(time.time() - t0, 1), ev["report"]["id"]
            if ev["type"] == "error":
                err = ev["msg"]
    return {"client": i, "first_claim_s": first, "done_s": done, "queued": queued, "report": rid, "error": err}


async def main():
    base, topic, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    topics = topic.split("|")
    async with httpx.AsyncClient(timeout=400) as c:
        h0 = (await c.get(base + "/api/health")).json().get("flights", {})
        t0 = time.time()
        res = await asyncio.gather(*[one(c, base, topics[i % len(topics)], i, t0) for i in range(n)])
        h1 = (await c.get(base + "/api/health")).json().get("flights", {})
    for r in res:
        print(r)
    print("pipelines started:", h1.get("started", 0) - h0.get("started", 0), "joined:", h1.get("joined", 0) - h0.get("joined", 0),
          "distinct reports:", len({r["report"] for r in res if r["report"]}))


asyncio.run(main())
