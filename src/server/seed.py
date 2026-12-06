"""预生成「争议榜」：python -m server.seed [话题...]
无参数：取热榜前 30，用 LLM 挑出最适合做事实体检的话题，串行生成并标记为精选。
热榜接口 100 次/天，只在这里调用。"""
from __future__ import annotations

import asyncio
import sys
from typing import List

from . import db, llm, zhihu_api
from .pipeline import run as pipeline
from .pipeline.models import RankOut

RANK_SYS = (
    "你是知乎内容编辑。从热榜条目中挑出最适合做『观点体检』的话题：存在真实分歧、涉及可以用公开资料核对的事实"
    "（数据、政策、事件经过、科学结论），观点之间有张力。排除：纯娱乐八卦、纯个人情感倾诉、无法核查的玄学、"
    "涉及未成年人隐私、色情暴力、敏感政治动员的话题。返回最多 N 个，按适合度从高到低，why ≤30 字。title 必须原样取自输入。")


async def pick(n: int) -> List[str]:
    hot = await zhihu_api.hot_list(30)
    titles = {h["title"] for h in hot}
    out = await llm.chat_json("rank", RANK_SYS, {"N": n, "hot": [{"title": h["title"], "summary": h["summary"][:80]} for h in hot]}, RankOut)
    return [t.title for t in out.topics if t.title in titles][:n]


async def one(topic: str) -> bool:
    try:
        async for ev in pipeline.run(topic):
            if ev["type"] == "done":
                db.save_report(ev["report"], featured=True)
                print("ok  ", topic[:40], ev["report"]["stats"], flush=True)
                return True
    except Exception as e:
        print("fail", topic[:40], repr(e)[:120], flush=True)
    return False


async def main(topics: List[str], n: int = 8) -> None:
    topics = topics or await pick(n)
    print("话题:", topics, flush=True)
    for t in topics:  # 串行，避免瞬时并发触发知乎限流
        await one(t)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
