"""SQLite：接口响应缓存 + 报告库。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, List, Optional

from .config import DB_PATH

_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT, exp INTEGER);
            CREATE TABLE IF NOT EXISTS reports(
              id TEXT PRIMARY KEY, topic TEXT, created INTEGER, featured INTEGER DEFAULT 0, body TEXT);
            CREATE INDEX IF NOT EXISTS idx_reports_created ON reports(created DESC);
            """
        )
    return _conn


def cache_get(key: str) -> Optional[Any]:
    with _lock:
        row = conn().execute("SELECT v, exp FROM kv WHERE k=?", (key,)).fetchone()
    if not row or row[1] < time.time():
        return None
    return json.loads(row[0])


def cache_set(key: str, value: Any, ttl: int) -> None:
    with _lock:
        conn().execute(
            "INSERT OR REPLACE INTO kv(k,v,exp) VALUES(?,?,?)",
            (key, json.dumps(value, ensure_ascii=False), int(time.time()) + ttl),
        )
        conn().commit()


def save_report(report: dict, featured=False) -> None:  # featured: 0/False 普通，1/True 首页精选，2 审计台标本
    with _lock:
        # 访客重跑同一话题时保留原有的精选/标本标记，否则首页报告会在 24 小时后被重跑顶掉
        old = conn().execute("SELECT featured FROM reports WHERE id=?", (report["id"],)).fetchone()
        keep = int(featured) or (old[0] if old else 0)
        conn().execute(
            "INSERT OR REPLACE INTO reports(id,topic,created,featured,body) VALUES(?,?,?,?,?)",
            (report["id"], report["topic"], int(time.time()), keep,
             json.dumps(report, ensure_ascii=False)),
        )
        conn().commit()


def get_report(rid: str) -> Optional[dict]:
    with _lock:
        row = conn().execute("SELECT body FROM reports WHERE id=?", (rid,)).fetchone()
    return json.loads(row[0]) if row else None


def get_report_featured(rid: str) -> int:
    with _lock:
        row = conn().execute("SELECT featured FROM reports WHERE id=?", (rid,)).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def list_reports(featured_only: bool = False, limit: int = 30) -> List[dict]:
    sql = "SELECT body FROM reports {} ORDER BY created DESC LIMIT ?".format(
        "WHERE featured=1" if featured_only else "")
    with _lock:
        rows = conn().execute(sql, (limit,)).fetchall()
    out = []
    for (b,) in rows:
        r = json.loads(b)
        item = {k: r.get(k) for k in ("id", "topic", "created_at", "conclusion", "stats")}
        cnt: dict = {}
        for s in r.get("stances", []):
            for c in s["claims"]:
                if c["kind"] == "fact" and not c["verdict"].get("skipped"):
                    cnt[c["verdict"]["label"]] = cnt.get(c["verdict"]["label"], 0) + 1
        item["counts"] = cnt
        item["flag"] = next(({"label": f["label"], "text": f["text"]} for f in r.get("flags", [])), None)
        out.append(item)
    return out


def set_featured(rid: str, value: int) -> None:
    with _lock:
        conn().execute("UPDATE reports SET featured=? WHERE id=?", (value, rid))
        conn().commit()


def featured_reports() -> List[dict]:
    with _lock:
        rows = conn().execute("SELECT body FROM reports WHERE featured=1 ORDER BY created DESC").fetchall()
    return [json.loads(b) for (b,) in rows]


def list_samples() -> List[dict]:
    with _lock:
        rows = conn().execute("SELECT body FROM reports WHERE featured=2 ORDER BY created ASC").fetchall()
    out = []
    for (b,) in rows:
        r = json.loads(b)
        out.append({k: r.get(k) for k in ("id", "topic", "mode", "mode_label", "question", "conclusion", "stats", "created_at")})
    return out
