"""请求级身份、时钟及业务事务。权限必须与所保护的数据在同一快照中读取。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from sqlite3 import Connection
from time import time_ns
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, Request

from contracts.materials import LibraryEngine

from .db import Database

COOKIE_NAME = "mp_session"
COOKIE_SECONDS = 365 * 24 * 60 * 60
Clock = Callable[[], int]
ObserveHook = Callable[[Connection, dict], object]
DeactivateHook = Callable[[Connection, str, str, int], None]


def system_time() -> int:
    return time_ns() // 1_000_000


def timestamp(ms: int) -> str:
    instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)
    return instant.isoformat(timespec="milliseconds")


def identifier() -> str:
    return str(uuid4())


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def denied() -> ApiError:
    return ApiError(403, "ACCESS_DENIED", "当前范围不可访问。")


def session_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def find_learner(db: Connection, digest: str, now: int) -> str | None:
    row = db.execute(
        "SELECT learner_id FROM sessions WHERE token_hash=? AND expires_at>?", (digest, now)
    ).fetchone()
    return row["learner_id"] if row else None


@dataclass(frozen=True)
class Services:
    database: Database
    engine: LibraryEngine
    clock: Clock
    # M2 在原事务中撤销停用点的排期。回调不得另行提交。
    on_deactivate: DeactivateHook | None = None
    observe: ObserveHook | None = None


@dataclass(frozen=True)
class Session:
    services: Services
    digest: str

    def learner(self, db: Connection) -> str:
        learner_id = find_learner(db, self.digest, self.services.clock())
        if not learner_id:
            raise ApiError(401, "SESSION_REQUIRED", "当前会话已失效，请刷新后重试。")
        return learner_id

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[tuple[Connection, str]]:
        with self.services.database.transaction(write=write) as db:
            yield db, self.learner(db)


def current_session(request: Request) -> Session:
    return Session(request.app.state.services, session_hash(request.cookies.get(COOKIE_NAME, "")))


Current = Annotated[Session, Depends(current_session)]
