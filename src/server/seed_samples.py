"""预生成审计台「一键体验」标本：python -m server.seed_samples
直答标本调用知乎直答现场作答；草稿标本是我们为演示编写的文字，已在页面上明示，不是真实答主的内容。"""
from __future__ import annotations

import asyncio

from . import db
from .pipeline import audit

DRAFTS = [
    ("示例草稿：35 岁程序员转行考公",
     "35 岁以上的程序员基本找不到工作，转行是唯一出路。考公的年龄上限一直是 35 周岁，过了就没机会了。"
     "公务员的工作非常稳定，收入也比互联网高。我身边没有一个人后悔考公，这是最好的选择。"
     "个税起征点是每月 5000 元，所以考上之后到手工资不会被税拿走太多。"),
    ("示例草稿：买手机与新能源车",
     "苹果最新发布的手机是 iPhone 14，性能已经够用三年。新能源汽车的购置税一直全免，没有任何变化。"
     "比亚迪 2023 年销量超过 300 万辆，是全球销量最高的车企。ChatGPT 目前最强的模型是 GPT-3.5。"
     "我觉得现在入手最合适，再等就亏了。"),
]
QUESTIONS = ["35岁程序员转行考公现实吗", "现在买新能源汽车还有哪些购置税优惠"]


async def one(mode: str, **kw) -> None:
    try:
        async for ev in audit.run(kw.get("text", ""), mode, kw.get("question", "")):
            if ev["type"] == "done":
                r = ev["report"]
                if "title" in kw:
                    r["topic"] = kw["title"]
                db.save_report(r, featured=2)
                print("ok  ", r["topic"], r["stats"].get("traceable_rate"), r["stats"].get("counts"), flush=True)
    except Exception as e:
        print("fail", mode, repr(e)[:150], flush=True)


async def main() -> None:
    for q in QUESTIONS:
        await one("zhida", question=q)
        await one("plain", question=q)  # 同题的普通 AI 回答，供双栏 PK 对照
    for title, text in DRAFTS:
        await one("draft", text=text, title=title)


if __name__ == "__main__":
    asyncio.run(main())
