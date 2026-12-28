"""认证、会话轮换和确认旧空间归属。失败计数在拒绝响应之前提交。"""

from importlib.util import find_spec
from sqlite3 import Connection, Row

from fastapi import APIRouter, Request, Response

from server.context import ApiError, Current
from server.inputs import Input

from . import accounts, passwords, sessions

router = APIRouter()


class Confirmation(Input):
    confirm: bool


def _failed() -> ApiError:
    return ApiError(401, "INVALID_CREDENTIALS", "账号或密码不正确。")


def _counter_policy(db: Connection) -> tuple[int, int]:
    if find_spec("server.settings"):
        from server.settings import values

        config = values(db)
        return config["loginAttempts"], config["lockMinutes"]
    return 5, 15


def _authenticate(
    db: Connection, username: str, checked_digest: str | None, valid: bool, now: int
) -> Row | ApiError:
    row = db.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
    if not row or row["password_digest"] != checked_digest:
        return _failed()
    if row["disabled"]:
        return ApiError(403, "ACCOUNT_DISABLED", "账号已被禁用，请联系管理员。")
    locked = ApiError(423, "ACCOUNT_LOCKED", "连续输错次数过多，请在锁定结束后重试。")
    if row["locked_until"] is not None and row["locked_until"] > now:
        return locked
    if valid:
        db.execute(
            """UPDATE accounts SET failures=0,failure_limit=NULL,lock_minutes=NULL,
                   locked_until=NULL WHERE id=?""",
            (row["id"],),
        )
        return row
    new_cycle = not row["failures"] or row["locked_until"] is not None
    limit, minutes = _counter_policy(db) if new_cycle else (row["failure_limit"], row["lock_minutes"])
    failures = 1 if new_cycle else row["failures"] + 1
    until = now + minutes * 60000 if failures >= limit else None
    db.execute(
        """UPDATE accounts SET failures=?,failure_limit=?,lock_minutes=?,locked_until=? WHERE id=?""",
        (failures, limit, minutes, until, row["id"]),
    )
    return locked if until else _failed()


@router.get("/auth/me")
def me(session: Current):
    with session.transaction() as (db, learner):
        return sessions.identity(db, learner, session.digest, session.services.clock())


@router.post("/auth/register", status_code=201)
def register(data: passwords.Registration, session: Current, request: Request, response: Response):
    hashed = passwords.encode(data.password)
    with session.services.database.transaction(write=True) as db:
        now = session.services.clock()
        row = accounts.create(db, data, hashed, now)
        token, result = sessions.sign_in(db, session, row, now)
    sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return result


@router.post("/auth/login")
def login(data: passwords.Credentials, session: Current, request: Request, response: Response):
    with session.services.database.transaction() as db:
        current = db.execute(
            "SELECT password_digest FROM accounts WHERE username=?", (data.username,)
        ).fetchone()
        digest = current[0] if current else None
    valid = passwords.verify(data.password, digest)
    with session.services.database.transaction(write=True) as db:
        now = session.services.clock()
        if session.expected is not None:
            session.learner(db)
        row = _authenticate(db, data.username, digest, valid, now)
        if not isinstance(row, ApiError):
            token, result = sessions.sign_in(db, session, row, now)
    if isinstance(row, ApiError):
        raise row
    sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return result


@router.post("/auth/logout")
def logout(session: Current, request: Request, response: Response):
    with session.services.database.transaction(write=True) as db:
        token, result, seconds = sessions.logout(db, session, session.services.clock())
    sessions.cookie(request, response, token, seconds)
    return result


@router.post("/auth/claim")
def claim(data: Confirmation, session: Current, request: Request, response: Response):
    if not data.confirm:
        raise ApiError(422, "CONFIRM_REQUIRED", "关联旧学习空间需要本人确认。")
    with session.transaction(write=True) as (db, learner):
        token, result = sessions.claim(db, session, learner, session.services.clock())
    sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return result
