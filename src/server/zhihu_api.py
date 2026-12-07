"""知乎开放平台 HTTP 封装：统一鉴权、缓存、错误降级。参考 references/http-api.md。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any, Dict, List, Optional

import httpx

from . import config, db


class ZhihuError(Exception):
    def __init__(self, code: Any, message: str):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


class QuotaError(ZhihuError):
    """30001 频率限制 / 30002 配额限制：上层应降级到缓存，不要重试。"""


_EM = re.compile(r"</?em>")


def clean(text: str) -> str:
    return _EM.sub("", text or "").strip()


def _key(path: str, params: Dict[str, Any]) -> str:
    raw = path + json.dumps(params, sort_keys=True, ensure_ascii=False)
    return "api:" + hashlib.sha1(raw.encode()).hexdigest()


# 知乎开放平台对并发有频控（30001）：全局并发上限 + 最小间隔 + 有限次退避重试，绝不死循环
_GAP = 0.45
_last = [0.0]
_prims: Dict[int, tuple] = {}


def _locks():
    """Py3.9 下模块级创建的 asyncio 原语会绑定错误的事件循环，按运行中的 loop 懒创建。"""
    lid = id(asyncio.get_running_loop())
    if lid not in _prims:
        _prims[lid] = (asyncio.Semaphore(2), asyncio.Lock(),
                       httpx.AsyncClient(timeout=20, limits=httpx.Limits(max_keepalive_connections=4)))
    return _prims[lid]


_BACKOFF = (1.0, 2.5, 5.0)


async def _throttled_get(path: str, params: Dict[str, Any], extra: Optional[Dict[str, str]] = None) -> dict:
    headers = {"Authorization": "Bearer " + config.ZHIHU_ACCESS_SECRET,
               "Content-Type": "application/json"}
    headers.update(extra or {})
    sem, gap_lock, client = _locks()
    for attempt in range(len(_BACKOFF) + 1):
        async with sem:
            async with gap_lock:
                wait = _GAP - (time.time() - _last[0])
                if wait > 0:
                    await asyncio.sleep(wait)
                _last[0] = time.time()
            headers["X-Request-Timestamp"] = str(int(time.time()))
            r = await client.get(config.ZHIHU_BASE + path, params=params, headers=headers)
        try:
            body = r.json()
        except Exception:
            raise ZhihuError("HTTP%d" % r.status_code, "非 JSON 响应")
        code = body.get("Code")
        if code == 30002:
            raise QuotaError(code, body.get("Message", "quota exceeded"))
        if code == 30001:
            if attempt < len(_BACKOFF):
                await asyncio.sleep(_BACKOFF[attempt])
                continue
            raise QuotaError(code, body.get("Message", "rate limited"))
        if code != 0:
            raise ZhihuError(code, body.get("Message", "error"))
        return body.get("Data") or {}
    raise QuotaError(30001, "rate limited")


async def _get(path: str, params: Dict[str, Any], ttl: Optional[int] = None) -> dict:
    ttl = config.API_CACHE_TTL if ttl is None else ttl
    key = _key(path, params)
    if ttl > 0:
        hit = db.cache_get(key)
        if hit is not None:
            return hit
    if config.ZHIHU_MOCK:
        from . import mock
        data = mock.zhihu(path, params)
    else:
        data = await _throttled_get(path, params)
    if ttl > 0:
        db.cache_set(key, data, ttl)
    return data


def _norm(it: dict) -> dict:
    """统一字段，便于流水线使用。"""
    return {
        "id": str(it.get("ContentID") or it.get("ContentToken") or it.get("Url", "")),
        "title": clean(it.get("Title", "")),
        "text": clean(it.get("ContentText") or it.get("Summary") or ""),
        "url": it.get("Url", ""),
        "type": it.get("ContentType", ""),
        "votes": int(it.get("VoteUpCount") or 0),
        "comments": int(it.get("CommentCount") or 0),
        "author": it.get("AuthorName", ""),
        "authority": int(it.get("AuthorityLevel") or 1),
        "badge": (it.get("AuthorBadgeText") or "").strip(),
        "edit_time": int(it.get("EditTime") or 0),
        "top_comments": [clean(c.get("Content", "")) for c in (it.get("CommentInfoList") or [])][:3],
    }


async def zhihu_search(query: str, count: int = 10) -> List[dict]:
    d = await _get("/api/v1/content/zhihu_search", {"Query": query, "Count": min(count, 10)})
    return [_norm(i) for i in d.get("Items", [])]


def is_zhihu_url(url: str) -> bool:
    m = re.match(r"https?://([^/:?#]+)", url or "")
    host = (m.group(1) if m else "").lower()
    return host.endswith("zhihu.com") or host.endswith("zhimg.com")


_QUESTION_URL = re.compile(r"https?://(?:www\.|m\.)?zhihu\.com/question/(\d+)")


def extract_question_url(text: str) -> Optional[str]:
    """从用户输入或热榜链接中提取规范化的知乎问题 URL（用于联动 question_answers 接口）。"""
    m = _QUESTION_URL.search(text or "")
    return ("https://www.zhihu.com/question/" + m.group(1)) if m else None


async def global_search(query: str, count: int = 10, search_db: str = "all",
                        flt: str = "", exclude_zhihu: bool = True) -> List[dict]:
    """外部证据检索。默认排除知乎自身内容，避免「拿知乎核查知乎」。"""
    p: Dict[str, Any] = {"Query": query, "Count": min(count * 2 if exclude_zhihu else count, 20),
                         "SearchDB": search_db}
    if flt:
        p["Filter"] = flt
    d = await _get("/api/v1/content/global_search", p)
    items = [_norm(i) for i in d.get("Items", [])]
    if exclude_zhihu:
        items = [i for i in items if not is_zhihu_url(i["url"])]
    return items[:count]


async def hot_list(limit: int = 30) -> List[dict]:
    d = await _get("/api/v1/content/hot_list", {"Limit": limit}, ttl=1800)
    return [{"title": clean(i.get("Title", "")), "url": i.get("Url", ""),
             "summary": clean(i.get("Summary", "")), "thumb": i.get("ThumbnailUrl", "")}
            for i in d.get("Items", [])]


async def question_answers(question_url: str, limit: int = 20) -> List[dict]:
    d = await _get("/api/v1/content/question_answers",
                   {"QuestionUrl": question_url, "Limit": limit, "Offset": 0})
    return [{"id": i.get("ContentToken", ""), "url": i.get("Url", ""),
             "text": clean(i.get("Summary", "")), "type": i.get("ContentType", "")}
            for i in d.get("Items", [])]


async def zhida_answer(question: str, model: str = "zhida-fast-1p5") -> str:
    """调用知乎直答生成回答，用于「审计直答」。额度 100 次/天，缓存 12 小时，另有每日上限保护。"""
    key = "zhida_ans:" + hashlib.sha1((model + question).encode()).hexdigest()
    hit = db.cache_get(key)
    if hit:
        return hit
    day = time.strftime("%Y%m%d")
    used = db.cache_get("zhida_audit_used:" + day) or 0
    if used >= config.ZHIDA_AUDIT_CAP:
        raise QuotaError(30001, "今日直答审计额度已用完，请明天再试，或改为粘贴一段回答")
    if config.ZHIHU_MOCK:
        from . import mock
        text = mock.zhida_answer(question)
    else:
        _, _, client = _locks()
        r = await client.post(config.ZHIHU_BASE + "/v1/chat/completions", timeout=120,
                              headers={"Authorization": "Bearer " + config.ZHIHU_ACCESS_SECRET,
                                       "X-Request-Timestamp": str(int(time.time()))},
                              json={"model": model, "stream": False,
                                    "messages": [{"role": "user", "content": question}]})
        if r.status_code == 429:
            raise QuotaError(30001, "直答繁忙，请稍后再试")
        if r.status_code != 200:
            raise ZhihuError(r.status_code, "直答调用失败")
        body = r.json()
        if body.get("Code") in (30001, 30002):  # 限流或配额耗尽时也可能以 HTTP 200 返回业务错误码
            raise QuotaError(body.get("Code"), "直答繁忙或额度已用尽，请稍后再试")
        if not body.get("choices"):
            raise ZhihuError(body.get("Code"), "直答没有返回内容")
        text = body["choices"][0]["message"]["content"]
    db.cache_set("zhida_audit_used:" + day, used + 1, 2 * 86400)
    db.cache_set(key, text, 12 * 3600)
    return text


async def user_get(path: str, params: Dict[str, Any], oauth_token: str) -> dict:
    """代表已授权用户读取公开范围内的数据（收藏夹等）。不缓存、不落盘；令牌只出现在请求头。"""
    return await _throttled_get(path, params, {"X-OAuth-Token": oauth_token})
