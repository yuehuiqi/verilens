"""信源独立性检测（回声室识别）：字符 n-gram MinHash 估计 Jaccard，近似重复的来源并为一簇。
用途：十篇文章其实是同一源头改写时，只算 1 个独立信源。纯 Python，无第三方依赖。"""
from __future__ import annotations

import hashlib
from typing import Dict, List

from .quoteguard import normalize_with_map

NUM_PERM = 64
NGRAM = 4
_MASK = (1 << 61) - 1
_P = [(0x9E3779B97F4A7C15 * (i + 1)) & _MASK | 1 for i in range(NUM_PERM)]
_Q = [(0xC2B2AE3D27D4EB4F * (i + 7)) & _MASK for i in range(NUM_PERM)]


def _shingles(text: str) -> set:
    t, _ = normalize_with_map(text)
    if len(t) < NGRAM:
        return {t} if t else set()
    return {t[i:i + NGRAM] for i in range(len(t) - NGRAM + 1)}


def signature(text: str) -> List[int]:
    sh = _shingles(text)
    if not sh:
        return [0] * NUM_PERM
    hs = [int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "big") for s in sh]
    return [min(((a * h + b) & _MASK) for h in hs) for a, b in zip(_P, _Q)]


def similarity(a: List[int], b: List[int]) -> float:
    return sum(1 for x, y in zip(a, b) if x == y) / NUM_PERM


def cluster(texts: List[str], threshold: float = 0.35) -> List[int]:
    """返回每条文本所属簇编号（0..k-1）。n 很小（≤30），O(n²) 足够。"""
    sigs = [signature(t) for t in texts]
    parent = list(range(len(texts)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if similarity(sigs[i], sigs[j]) >= threshold:
                parent[find(i)] = find(j)
    ids: Dict[int, int] = {}
    return [ids.setdefault(find(i), len(ids)) for i in range(len(texts))]
