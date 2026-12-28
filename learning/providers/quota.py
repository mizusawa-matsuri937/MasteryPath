"""Optional, process-safe accounting for explicitly authorized API verification.

The database records only a request ordinal, classification and local time.
Reservation precedes network I/O. Retries and failures consume separate slots.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

import httpx


class QuotaError(RuntimeError):
    pass


def create(path: Path, limit: int):
    if limit < 1 or limit > 1_000_000:
        raise ValueError("请求上限必须在 1 至 1000000 之间。")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE allowance(id INTEGER PRIMARY KEY CHECK(id=1),cap INTEGER NOT NULL CHECK(cap>0))"
        )
        db.execute("INSERT INTO allowance VALUES(1,?)", (limit,))
        db.execute(
            "CREATE TABLE calls(id INTEGER PRIMARY KEY,started_at INTEGER NOT NULL,kind TEXT NOT NULL)"
        )


def status(path: Path, *, reserve: str | None = None) -> tuple[int, int]:
    mode = "rw" if reserve else "ro"
    try:
        if not path.is_file() or path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise QuotaError("授权计数库不存在或权限不正确。")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE" if reserve else "BEGIN")
            allowance = db.execute("SELECT cap FROM allowance WHERE id=1").fetchone()
            if not allowance:
                raise QuotaError("授权计数库未初始化。")
            cap = allowance[0]
            used = db.execute("SELECT count(*) FROM calls").fetchone()[0]
            if reserve:
                if used >= cap:
                    raise QuotaError("获准的 API 请求次数已用完。")
                db.execute("INSERT INTO calls(started_at,kind) VALUES(?,?)", (time.time_ns(), reserve))
                used += 1
            return used, cap
    except (OSError, sqlite3.Error):
        raise QuotaError("无法安全核对本次 API 验证额度。") from None


def charge(path: Path, request: httpx.Request) -> None:
    url = request.url
    if (
        url.scheme != "https"
        or url.host != "api.deepseek.com"
        or url.port not in (None, 443)
        or url.userinfo
        or url.query
        or url.fragment
    ):
        raise QuotaError("验收请求只能发往获准的 DeepSeek 接口。")
    route = url.raw_path.removeprefix(b"/v1").decode("ascii")
    if (request.method, route) not in (("POST", "/chat/completions"), ("GET", "/models")):
        raise QuotaError("不在本次验证范围内的服务入口。")
    status(path, reserve=route[1:])
