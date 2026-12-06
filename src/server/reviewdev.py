"""「有反例」复核的开发集测试：python -m server.reviewdev
eval/review_dev.json 来自线上真实报告，在写复核之前由开发者人工标注（keep 应保留 / drop 论证站不住 / unsure 两可不计分）。与 60 条评测集不重叠。"""
from __future__ import annotations

import asyncio
import json
import os
import sys

from . import llm
from .evalrun import ROOT
from .pipeline import run as pl
from .pipeline.models import ReviewOut


async def main() -> None:
    who = sys.argv[1:] or [pl.REVIEWER]
    data = json.loads((ROOT / "eval/review_dev.json").read_text("utf-8"))
    res = {}
    for w in who:
        async def one(x):
            jin = {"claim": x["claim"], "quote": x["quote"], "context": "", "source_title": x["title"], "source_year": x["year"], "judge_reason": x["reason"]}
            return await llm.chat_json("review", pl.REVIEW_SYS, jin, ReviewOut, prefer=w)
        out = await asyncio.gather(*[one(x) for x in data])
        hit = lambda lab, keep: "%d/%d" % (sum((r.relation == "contradicts") == keep for x, r in zip(data, out) if x["label"] == lab), sum(x["label"] == lab for x in data))  # noqa: E731
        res[w] = {"kept_valid": hit("keep", True), "dropped_invalid": hit("drop", False),
                  "rows": [{"id": x["id"], "label": x["label"], "relation": r.relation, "why": r.why} for x, r in zip(data, out)]}
        print(w, "应保留的保留", res[w]["kept_valid"], "；站不住的拦下", res[w]["dropped_invalid"])
        for x, r in zip(data, out):
            if x["label"] == "unsure" or (r.relation == "contradicts") != (x["label"] == "keep"):
                print("  ", x["id"], x["label"], "→", r.relation, x["claim"][:30], "|", r.why[:60])
    if os.environ.get("EVAL_OUT"):
        open(os.environ["EVAL_OUT"], "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
