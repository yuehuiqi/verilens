"""FastAPI 入口：报告库、SSE 流式生成、热榜、静态前端。"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Deque, Dict

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, llm, oauth, zhihu_api, zhihu_scenes
from pydantic import BaseModel, Field
from .pipeline import audit as audit_pipeline
from .pipeline import mirror as mirror_pipeline
from .pipeline import premise as premise_pipeline
from .pipeline import quoteguard
from .pipeline import run as pipeline

app = FastAPI(title="真知镜 · 知乎观点体检站")
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)  # 跳过 text/event-stream，不影响流式进度
WEB = Path(__file__).resolve().parents[1] / "web"

log = logging.getLogger("zhenzhijing")
_hits: Dict[str, Deque[float]] = defaultdict(deque)
_all_hits: Deque[float] = deque()


class Flight:
    """同一个话题的在途任务：第一个请求负责跑，之后相同请求直接旁听事件流，不重复调用接口。"""

    def __init__(self) -> None:
        self.events: list = []
        self.done = False
        self.cond = asyncio.Condition()


_flights: Dict[str, Flight] = {}
_sem: "asyncio.Semaphore | None" = None


def _semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(config.MAX_PIPELINES)
    return _sem


def friendly(e: Exception) -> str:
    """把异常换成用户能看懂的话。原始错误（可能含上游响应）只写服务端日志。"""
    log.warning("pipeline failed: %r", e)
    if isinstance(e, zhihu_api.QuotaError):
        return e.message if re.search("[\u4e00-\u9fff]", str(e.message)) else "知乎接口繁忙或今日额度已用尽，请稍后再试，或先看首页的精选报告"
    if isinstance(e, llm.LLMError):
        return "大模型服务暂时不可用，请稍后再试，或先看首页的精选报告"
    if type(e) is RuntimeError and re.search("[\u4e00-\u9fff]", str(e)):
        return str(e)
    return "服务暂时不可用，请稍后再试，或先看首页的精选报告"


async def _push(f: Flight, ev: dict) -> None:
    async with f.cond:
        f.events.append(ev)
        f.cond.notify_all()


async def _run_flight(key: str, f: Flight, factory) -> None:
    try:
        if _semaphore().locked():
            await _push(f, {"type": "step", "name": "queue", "pct": 1, "msg": "当前体检较多，正在排队"})
        async with _semaphore():
            async for ev in factory():
                if ev["type"] == "done":
                    db.save_report(ev["report"], featured=ev.get("featured", 0))
                await _push(f, ev)
    except Exception as e:
        await _push(f, {"type": "error", "msg": friendly(e)})
    finally:
        async with f.cond:
            f.done = True
            f.cond.notify_all()
        _flights.pop(key, None)


async def _follow(f: Flight):
    i = 0
    while True:
        async with f.cond:
            await f.cond.wait_for(lambda: i < len(f.events) or f.done)
            batch, i = f.events[i:], len(f.events)
            fin = f.done and i >= len(f.events)
        for ev in batch:
            yield ev
        if fin:
            return


_stats = {"started": 0, "joined": 0}


def _start_or_join(key: str, factory) -> "tuple[Flight, bool]":
    f = _flights.get(key)
    if f:
        _stats["joined"] += 1
        return f, False
    _stats["started"] += 1
    f = _flights[key] = Flight()
    asyncio.get_running_loop().create_task(_run_flight(key, f, factory))
    return f, True


def _client_ip(request: Request) -> str:
    """在本地反代（如 Tailscale Funnel / Nginx）后取 X-Forwarded-For 首跳，避免全网共用一个限流桶。"""
    host = request.client.host if request.client else "?"
    if host in ("127.0.0.1", "::1"):
        xff = request.headers.get("x-forwarded-for", "")
        first = xff.split(",")[0].strip()
        if first:
            return first
        xri = request.headers.get("x-real-ip", "").strip()
        if xri:
            return xri
    return host


def _limited(ip: str) -> bool:
    now = time.time()
    q = _hits[ip]
    while q and q[0] < now - 3600:
        q.popleft()
    while _all_hits and _all_hits[0] < now - 86400:
        _all_hits.popleft()
    if len(q) >= config.RATE_LIMIT_PER_HOUR or len(_all_hits) >= config.GLOBAL_LIMIT_PER_DAY:
        return True
    q.append(now)
    _all_hits.append(now)
    return False


def _sse(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


@app.get("/api/health")
def health():
    return {"ok": True, "engine": config.ENGINE, "zhihu_mock": config.ZHIHU_MOCK, "llm_mock": config.LLM_MOCK,
            "flights": dict(_stats), "running": len(_flights)}


@app.get("/api/reports")
def reports(featured: bool = False):
    return {"items": db.list_reports(featured_only=featured)}


@app.get("/api/samples")
def samples():
    return {"items": db.list_samples()}


@app.get("/api/reports/{rid}")
def report(rid: str):
    r = db.get_report(rid)
    if not r:
        raise HTTPException(404, "报告不存在")
    if not r.get("premises"):
        curated = premise_pipeline.curated_premises_for(r)
        if curated:
            r = dict(r, premises=curated)
    return r


@app.get("/api/zhihu-scenes")
def api_zhihu_scenes(rid: str = ""):
    if rid:
        r = db.get_report(rid)
        if not r:
            raise HTTPException(404, "报告不存在")
        return {"items": [zhihu_scenes.build_scene_from_report(r)]}
    return {"items": zhihu_scenes.list_curated_scenes()}


@app.get("/api/eval")
def eval_results():
    d = Path(__file__).resolve().parents[2] / "eval"
    try:
        out = json.loads((d / "results.json").read_text(encoding="utf-8"))
    except Exception:
        raise HTTPException(404, "评测结果不存在")
    try:
        out["notes"] = json.loads((d / "notes.json").read_text(encoding="utf-8"))
    except Exception:
        out["notes"] = {}
    out["reruns"] = []
    for p in sorted((d / "reruns").glob("*.json")):  # 同一评测集的复跑，和正式结果一起公开
        r = json.loads(p.read_text(encoding="utf-8"))
        out["reruns"].append({"label": r["label"], "metrics": r["metrics"], "miss": [x["id"] for x in r["rows"] if not x["ok"]]})
    return out


_LV = {"high": 2, "medium": 1}


def pick_highlight(reports: list) -> "dict | None":
    """首页标本：从精选报告里挑一条「已过时 / 有反例」的论断，按可信度、来源等级、知乎来源数排序。没有就不展示。"""
    best, score = None, None
    for r in reports:
        for s in r.get("stances", []):
            for c in s["claims"]:
                v = c["verdict"]
                e = v.get("evidence")
                if v["label"] not in ("outdated", "refuted") or not e or not e.get("excerpt"):
                    continue
                # 句子太长不适合首屏；可信度低或来源是自媒体的不上首页
                if v["confidence"]["level"] not in _LV or e["authority"] < 2 or len(c["text"]) > 60 or len(e["quote"]) > 130:
                    continue
                k = (_LV[v["confidence"]["level"]], e["authority"], v["label"] == "outdated", len(c["sources"]), -len(e["quote"]))
                if score is None or k > score:
                    score = k
                    best = {"report_id": r["id"], "topic": r["topic"], "claim_id": c["id"], "text": c["text"],
                            "label": v["label"], "reason": v.get("reason", ""), "quote": e["quote"],
                            "excerpt": e.get("excerpt"), "title": e["title"], "year": e["year"],
                            "authority": e["authority"], "url": e["url"]}
    return best


@app.get("/api/highlight")
def highlight():
    return {"item": pick_highlight(db.featured_reports())}


class GuardIn(BaseModel):
    text: str = Field(max_length=2000)
    quote: str = Field(max_length=400)


@app.post("/api/guard")
def guard(body: GuardIn):
    """评测页「现场骗一骗它」：直接调用线上同一个引用核对函数，不经过大模型，也不保存输入。"""
    return quoteguard.explain(body.quote, body.text)


@app.get("/api/hot")
async def hot():
    try:
        return {"items": (await zhihu_api.hot_list(20))}
    except Exception as e:  # noqa: BLE001 热榜只是入口，拿不到不影响其他功能
        log.warning("hot list failed: %r", e)
        return {"items": [], "error": "热榜暂时无法访问"}


@app.get("/api/analyze")
async def analyze(request: Request, topic: str, fresh: bool = False, qurl: str = ""):
    topic = topic.strip()
    detected_url = zhihu_api.extract_question_url(qurl) or zhihu_api.extract_question_url(topic) or ""
    max_len = 140 if detected_url else 80
    if not (2 <= len(topic) <= max_len):
        raise HTTPException(400, "话题长度需在 2-80 字之间")
    rid = pipeline.report_id(topic)
    cached = db.get_report(rid)
    protected = bool(cached and db.get_report_featured(rid) in (1, 2))
    fresh_ok = cached and not cached["stats"].get("partial") and (
        protected or time.time() - cached["created_at"] < config.REPORT_TTL
    )

    async def gen():
        if fresh_ok and not fresh:
            rep = cached
            if not rep.get("premises"):
                curated = premise_pipeline.curated_premises_for(rep)
                if curated:
                    rep = dict(rep, premises=curated)
            yield _sse({"type": "step", "name": "cache", "pct": 90, "msg": "命中已生成的报告"})
            yield _sse({"type": "done", "pct": 100, "report": rep, "cached": True})
            return
        key = "topic:" + rid
        if key not in _flights:
            ip = _client_ip(request)
            if _limited(ip):
                if cached:
                    yield _sse({"type": "done", "pct": 100, "report": cached, "cached": True,
                                "notice": "实时生成次数已达上限，已展示最近一次报告"})
                else:
                    yield _sse({"type": "error", "msg": "实时生成次数已达上限，请稍后再试，或先浏览首页已生成的报告"})
                return
        f, _ = _start_or_join(key, (lambda: pipeline.run(topic, question_url=detected_url)) if detected_url else (lambda: pipeline.run(topic)))
        async for ev in _follow(f):
            if ev["type"] == "error" and cached:  # 降级：有旧报告就给旧报告
                yield _sse({"type": "done", "pct": 100, "report": cached, "cached": True,
                            "notice": "实时生成失败（%s），已展示最近一次报告" % ev["msg"]})
                return
            yield _sse(ev)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class AuditIn(BaseModel):
    mode: str
    text: str = ""
    question: str = ""


@app.post("/api/audit")
async def audit(request: Request, body: AuditIn):
    if body.mode not in audit_pipeline.MODES:
        raise HTTPException(400, "未知模式")
    if body.mode in ("zhida", "plain"):
        if not (2 <= len(body.question.strip()) <= 100):
            raise HTTPException(400, "问题长度需在 2-100 字之间")
    elif not (30 <= len(body.text.strip()) <= audit_pipeline.MAX_TEXT):
        raise HTTPException(400, "文字需在 30-%d 字之间" % audit_pipeline.MAX_TEXT)
    rid = audit_pipeline.audit_id(body.mode, body.question if body.mode in ("zhida", "plain") else body.text)
    cached = db.get_report(rid)

    async def gen():
        if cached and not cached["stats"].get("partial"):
            yield _sse({"type": "done", "pct": 100, "report": cached, "cached": True})
            return
        key = "audit:" + rid
        if key not in _flights:
            ip = _client_ip(request)
            if _limited(ip):
                yield _sse({"type": "error", "msg": "实时生成次数已达上限，请稍后再试"})
                return
        f, _ = _start_or_join(key, lambda: audit_pipeline.run(body.text, body.mode, body.question))
        async for ev in _follow(f):
            yield _sse(ev)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


@app.get("/api/auth/status")
def auth_status(request: Request):
    sess = oauth.get_session(request.cookies.get(oauth.SESSION_COOKIE))
    return {"enabled": config.OAUTH_ENABLED, "mock": config.OAUTH_MOCK,
            "user": (sess["user"] if sess else None)}


@app.get("/api/auth/login")
def auth_login(request: Request):
    if not config.OAUTH_ENABLED:
        raise HTTPException(404, "登录功能尚未开放")
    resp = RedirectResponse(oauth.authorize_url(), status_code=302)
    resp.set_cookie(oauth.PENDING_COOKIE, oauth.new_pending(), max_age=600, httponly=True,
                    secure=_secure(request), samesite="lax", path="/")
    return resp


@app.get("/api/auth/callback")
async def auth_callback(request: Request, authorization_code: str = "", code: str = ""):
    code = authorization_code or code
    if not config.OAUTH_ENABLED or not code:
        raise HTTPException(400, "回调参数无效")
    if not oauth.consume_pending(request.cookies.get(oauth.PENDING_COOKIE)):
        raise HTTPException(400, "登录请求已失效，请回到首页重新发起登录")
    try:
        tok = await oauth.exchange(code)
    except Exception:
        raise HTTPException(502, "知乎授权失败，请重试")
    try:
        user = await oauth.profile(tok["access_token"])
    except Exception:
        user = {"fullname": "知乎已授权用户", "headline": "", "avatar_path": ""}
    sid = oauth.create_session(tok["access_token"], tok.get("expires_in", 3600), user)
    resp = RedirectResponse("/#/me", status_code=302)
    resp.set_cookie(oauth.SESSION_COOKIE, sid, max_age=3600, httponly=True, secure=_secure(request), samesite="lax", path="/")
    resp.delete_cookie(oauth.PENDING_COOKIE, path="/")
    return resp


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    oauth.drop_session(request.cookies.get(oauth.SESSION_COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(oauth.SESSION_COOKIE, path="/")
    return resp


@app.post("/api/me/mirror")
async def me_mirror(request: Request):
    sess = oauth.get_session(request.cookies.get(oauth.SESSION_COOKIE))
    if not sess:
        raise HTTPException(401, "请先登录")
    ip = _client_ip(request)

    async def gen():
        if _limited(ip):
            yield _sse({"type": "error", "msg": "操作太频繁，请稍后再试"})
            return
        try:
            async with _semaphore():
                async for ev in mirror_pipeline.run(sess["token"]):
                    yield _sse(ev)
        except zhihu_api.QuotaError:
            yield _sse({"type": "error", "msg": "知乎接口繁忙，请稍后再试"})
        except Exception as e:  # 令牌失效等：停止读取，不切换到其他身份
            yield _sse({"type": "error", "msg": friendly(e)})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


_DEMO_MEDIA = {
    "demo-web.mp4": ("video/mp4", ["demo-web.mp4", "真知镜-demo-web.mp4"]),
    "demo-poster.jpg": ("image/jpeg", ["demo-poster.jpg"]),
}


@app.api_route("/demo", methods=["GET", "HEAD"])
def demo_page():
    """免登录产品演示播放页（Style B 极简玻璃风，零个人隐私）。"""
    return FileResponse(WEB / "demo.html", headers={"Cache-Control": "no-cache"})


@app.api_route("/media/{filename}", methods=["GET", "HEAD"])
def demo_media(filename: str):
    """白名单媒体直出（原生支持 HTTP 206 Range 拖拽缓冲，视频文件存于仓库外媒体目录）。"""
    spec = _DEMO_MEDIA.get(filename)
    if not spec:
        raise HTTPException(404, "找不到该媒体资源")
    media_type, candidates = spec
    roots = [config.MEDIA_DIR, config.ROOT / "assets" / "video_prod"]
    for base in roots:
        for name in candidates:
            p = base / name
            if p.is_file():
                return FileResponse(p, media_type=media_type, headers={"Cache-Control": "public, max-age=3600"})
    raise HTTPException(404, "演示媒体尚未部署")


class FreshStatic(StaticFiles):
    """前端没有带版本号的构建产物，让浏览器每次校验，避免更新后新旧脚本混用。"""

    def file_response(self, *a, **k):
        resp = super().file_response(*a, **k)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", FreshStatic(directory=str(WEB)), name="static")
