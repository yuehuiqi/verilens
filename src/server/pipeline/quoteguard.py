"""QuoteGuard：程序化核对「引用原文」。

模型给出的 quote 必须真实出现在来源文本里（忽略空白/标点/全半角/大小写差异），
并返回其在原文中的位置，供前端高亮。找不到则判定为伪造引用。"""
from __future__ import annotations

import re
import unicodedata
from typing import List, Optional, Tuple

MIN_QUOTE = 8  # 归一化后至少 8 个字符，避免用极短片段蒙混


def _keep(c: str) -> bool:
    return unicodedata.category(c)[0] in ("L", "N")


def normalize_with_map(s: str) -> Tuple[str, List[int]]:
    out: List[str] = []
    idx: List[int] = []
    for i, ch in enumerate(s or ""):
        for c in unicodedata.normalize("NFKC", ch):
            if _keep(c):
                out.append(c.lower())
                idx.append(i)
    return "".join(out), idx


_NUM = re.compile(r"\d+(?:\.\d+)?")


def _numbers(s: str) -> List[str]:
    """数字序列（保留小数点）。字面归一化会忽略标点，39.72 与 3.972 必须靠这里区分。"""
    return _NUM.findall(re.sub(r"[\s,]", "", unicodedata.normalize("NFKC", s or "")))


SEP = "⋯"  # 引用由不相邻的多处原文拼成时的分隔符，每一段都必须能单独在原文中找到


def locate(quote: str, text: str, min_len: int = MIN_QUOTE) -> Optional[Tuple[int, int]]:
    """返回 quote 在 text 中的 [start, end) 原文下标；找不到返回 None。
    含分隔符时，每一段都必须按顺序出现在原文中，返回第一段的位置。"""
    if SEP in (quote or ""):
        first, pos = None, 0
        for part in [p for p in quote.split(SEP) if p.strip()]:
            sp = locate(part, text[pos:], min_len)
            if sp is None:
                return None
            sp = (sp[0] + pos, sp[1] + pos)
            first = first or sp
            pos = sp[1]
        return first
    nq, _ = normalize_with_map(quote)
    if len(nq) < min_len:
        return None
    nt, idx = normalize_with_map(text)
    pos = nt.find(nq)
    while pos >= 0:
        s, e = idx[pos], idx[pos + len(nq) - 1] + 1
        cut = (nq[0].isdigit() and pos > 0 and nt[pos - 1].isdigit() and idx[pos - 1] == s - 1) or (
            nq[-1].isdigit() and pos + len(nq) < len(nt) and nt[pos + len(nq)].isdigit() and idx[pos + len(nq)] == e)
        if not cut and _numbers(quote) == _numbers(text[s:e]):
            return s, e
        pos = nt.find(nq, pos + 1)
    return None


def excerpt(text: str, span: Tuple[int, int], pad: int = 70) -> dict:
    """截取命中位置附近的上下文，并给出命中片段在截取文本中的相对位置。"""
    s, e = span
    a, b = max(0, s - pad), min(len(text), e + pad)
    return {"text": text[a:b], "hl": [s - a, e - a], "head": a > 0, "tail": b < len(text)}


_SPLIT = re.compile(r"(?<=[。！？!?；;\n])")


def split_sentences(text: str, max_n: int = 14, min_len: int = 8) -> List[str]:
    """把证据切成可编号的句子：过短的并入前一句，最多 max_n 句。"""
    parts = [p.strip() for p in _SPLIT.split(text or "") if p.strip()]
    out: List[str] = []
    for p in parts:
        if out and len(normalize_with_map(p)[0]) < min_len:
            out[-1] += p
        else:
            out.append(p)
    return out[:max_n]


def quote_from_ids(text: str, ids: List[int]) -> Optional[str]:
    """按句子编号取出引用；编号无效或结果过短返回 None。引用必然来自原文。"""
    sents = split_sentences(text)
    ids = sorted({i for i in ids if isinstance(i, int)})[:2]
    if not ids or any(not (0 <= i < len(sents)) for i in ids):
        return None
    q = sents[ids[0]]
    for a, b in zip(ids, ids[1:]):
        q += ("" if b == a + 1 else SEP) + sents[b]
    if any(len(normalize_with_map(part)[0]) < MIN_QUOTE for part in q.split(SEP)):
        return None
    return q


def explain(quote: str, text: str) -> dict:
    """核对结果 + 人话原因，供评测页互动演示；判定本身只由 locate 决定。"""
    span = locate(quote, text)
    if span:
        return {"ok": True, "span": list(span), "reason": "每个字、每个数字都能在原文里定位到，放行。标点和全半角差异不影响。"}
    nq = normalize_with_map(quote)[0]
    if len(nq) < MIN_QUOTE:
        why = "引用太短（少于 %d 个字），容易断章取义，不接受。" % MIN_QUOTE
    elif nq in normalize_with_map(text)[0]:
        why = "文字对得上，但数字对不上（例如小数点挪了位，或只截了半个数字），拒绝。"
    else:
        why = "原文里找不到这句话，拒绝。线上遇到这种引用，结论会被强制改成「无法判断」。"
    return {"ok": False, "span": None, "reason": why}
