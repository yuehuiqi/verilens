"""知乎 OAuth 登录与会话。令牌只保存在服务端内存，浏览器只持有随机会话标识（HttpOnly Cookie）。
官方文档说明回调不回传 state，因此用「发起登录时下发的一次性 Cookie」做请求关联，防止他人伪造回调；这比 state 弱，见 README。"""
from __future__ import annotations

import secrets
import time
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx

from . import config

SESSION_COOKIE = "zzj_sid"
PENDING_COOKIE = "zzj_pending"
MAX_SESSIONS = 500
_sessions: Dict[str, Dict[str, Any]] = {}
_pending: Dict[str, float] = {}


def authorize_url() -> str:
    if config.OAUTH_MOCK:
        return "/api/auth/callback?authorization_code=mock"
    return "https://openapi.zhihu.com/authorize?" + urlencode(
        {"redirect_uri": config.OAUTH_REDIRECT_URI, "app_id": config.OAUTH_APP_ID, "response_type": "code"})


def new_pending() -> str:
    now = time.time()
    for k in [k for k, t in _pending.items() if t < now - 600]:
        _pending.pop(k, None)
    n = secrets.token_urlsafe(24)
    _pending[n] = now
    return n


def consume_pending(n: Optional[str]) -> bool:
    return bool(n) and _pending.pop(n, None) is not None


async def exchange(code: str) -> Dict[str, Any]:
    if config.OAUTH_MOCK:
        return {"access_token": "mock-token", "expires_in": 3600}
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post("https://openapi.zhihu.com/access_token", data={
            "app_id": config.OAUTH_APP_ID, "app_key": config.OAUTH_APP_KEY, "grant_type": "authorization_code",
            "redirect_uri": config.OAUTH_REDIRECT_URI, "code": code})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    nested = body.get("data") if isinstance(body.get("data"), dict) else (body.get("Data") if isinstance(body.get("Data"), dict) else {})
    token = body.get("access_token") or nested.get("access_token")
    expires_in = body.get("expires_in") or nested.get("expires_in") or 3600
    if r.status_code != 200 or not token:
        raise RuntimeError("授权码换取令牌失败")
    return {"access_token": token, "expires_in": expires_in}


async def profile(token: str) -> Dict[str, Any]:
    if config.OAUTH_MOCK:
        return {"fullname": "演示用户", "headline": "本地开发 Mock，非真实账号", "avatar_path": ""}
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get("https://openapi.zhihu.com/user", headers={"Authorization": "Bearer " + token})
    if r.status_code != 200:
        raise RuntimeError("获取用户信息失败")
    d = r.json()
    src = d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), dict) else (
        d.get("Data") if isinstance(d, dict) and isinstance(d.get("Data"), dict) else (
            d.get("user") if isinstance(d, dict) and isinstance(d.get("user"), dict) else d))
    if not isinstance(src, dict) or not (src.get("uid") or src.get("hash_id") or src.get("fullname") or src.get("Fullname") or src.get("name")):
        raise RuntimeError("获取用户信息失败")
    return {
        "fullname": src.get("fullname") or src.get("Fullname") or src.get("name") or "",
        "headline": src.get("headline") or src.get("Headline") or "",
        "avatar_path": src.get("avatar_path") or src.get("avatar_url") or src.get("AvatarUrl") or "",
    }


def create_session(token: str, expires_in: int, user: Dict[str, Any]) -> str:
    now = time.time()
    for k in [k for k, v in _sessions.items() if v["exp"] < now]:
        _sessions.pop(k, None)
    if len(_sessions) >= MAX_SESSIONS:
        _sessions.pop(min(_sessions, key=lambda k: _sessions[k]["exp"]), None)
    sid = secrets.token_urlsafe(32)
    _sessions[sid] = {"token": token, "exp": now + min(int(expires_in or 3600), 3600), "user": user}
    return sid


def get_session(sid: Optional[str]) -> Optional[Dict[str, Any]]:
    s = _sessions.get(sid or "")
    if not s:
        return None
    if s["exp"] < time.time():
        _sessions.pop(sid, None)
        return None
    return s


def drop_session(sid: Optional[str]) -> None:
    _sessions.pop(sid or "", None)
