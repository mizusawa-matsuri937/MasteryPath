"""一个账号会话至多携带一份旧访客空间的临时认领资格。客户端无法指定源或目标。"""

from secrets import token_urlsafe
from sqlite3 import Connection, IntegrityError, Row

from fastapi import Request, Response

from server.context import COOKIE_NAME, COOKIE_SECONDS, ApiError, Session, identifier, session_hash

from . import audit, require_account
from .accounts import APPLICATIONS, account_view, application_view, revoke

LOGIN_SECONDS = 7 * 86400


def cookie(request: Request, response: Response, token: str, seconds: int) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=seconds,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/",
    )


def new_guest(db: Connection, now: int, previous: tuple[str, int] | None = None) -> tuple[str, str, int]:
    if previous is None:
        learner, seconds = identifier(), COOKIE_SECONDS
        db.execute("INSERT INTO learners(id,created_at) VALUES(?,?)", (learner, now))
        expiry = now + seconds * 1000
    else:
        learner, expiry = previous
        seconds = max(1, (expiry - now) // 1000)
    token = token_urlsafe(32)
    created = db.execute(
        "INSERT INTO sessions(token_hash,learner_id,created_at,expires_at) VALUES(?,?,?,?)",
        (session_hash(token), learner, now, expiry),
    )
    if created.rowcount != 1:
        raise IntegrityError("guest session was not stored")
    return token, learner, seconds


def populated(db: Connection, learner: str) -> bool:
    # M1 访客记录必有其路径或资料库。已登录用户参与过的任何教学关系也构成冲突。
    return any(
        db.execute(f"SELECT 1 FROM {table} WHERE {field}=? LIMIT 1", (learner,)).fetchone()
        for table, field in (
            ("paths", "owner_id"),
            ("libraries", "owner_id"),
            ("membership_history", "learner_id"),
            ("course_members", "learner_id"),
            ("attempts", "learner_id"),
            ("courses", "teacher_id"),
        )
    )


def guest_candidate(db: Connection, digest: str, now: int) -> tuple[str, int] | None:
    row = db.execute(
        """SELECT learner_id,expires_at FROM sessions WHERE token_hash=? AND expires_at>?
           UNION ALL
           SELECT s.guest_id,s.guest_expires_at FROM account_sessions s JOIN accounts a ON a.id=s.account_id
           WHERE s.token_hash=? AND s.guest_expires_at>? AND s.expires_at>?
             AND s.revoked_at IS NULL AND a.disabled=0""",
        (digest, now, digest, now, now),
    ).fetchone()
    if not row or not populated(db, row[0]):
        return None
    if db.execute("SELECT 1 FROM accounts WHERE learner_id=?", (row[0],)).fetchone():
        return None
    return row[0], row[1]


def identity(db: Connection, learner: str, digest: str, now: int) -> dict:
    result = {
        "learnerId": learner,
        "account": None,
        "qualification": "NONE",
        "application": None,
        "canClaim": False,
        "claimConflict": False,
    }
    if not db.execute("SELECT 1 FROM accounts WHERE learner_id=?", (learner,)).fetchone():
        return result
    account = require_account(db, learner)
    latest = db.execute(
        APPLICATIONS + " WHERE account_id=? ORDER BY t.submitted_at DESC,t.rowid DESC LIMIT 1",
        (account["id"],),
    ).fetchone()
    result.update(
        account=account_view(account),
        qualification=account["qualification"],
        application=application_view(latest) if latest else None,
    )
    if guest_candidate(db, digest, now):
        result["claimConflict"] = populated(db, learner)
        result["canClaim"] = not result["claimConflict"]
    return result


def _discard(db: Connection, digest: str) -> None:
    db.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))
    db.execute("DELETE FROM account_sessions WHERE token_hash=?", (digest,))


def sign_in(
    db: Connection, session: Session, row: Row, now: int, *, claiming: bool = False
) -> tuple[str, dict]:
    if session.expected is not None and not claiming:
        session.learner(db)
    guest = None if claiming else guest_candidate(db, session.digest, now)
    _discard(db, session.digest)
    if guest:
        if db.execute(
            """SELECT 1 FROM account_sessions WHERE account_id=? AND guest_id IS NOT NULL
                         AND revoked_at IS NULL AND guest_expires_at>? AND expires_at>?""",
            (row["id"], now, now),
        ).fetchone():
            raise ApiError(409, "CLAIM_PENDING", "目标账号在另一设备有待处理的旧空间，请先确认或退出。")
        db.execute(
            """UPDATE account_sessions SET guest_id=NULL,guest_expires_at=NULL
                      WHERE guest_id=? AND (revoked_at IS NOT NULL OR expires_at<=? OR guest_expires_at<=?)""",
            (guest[0], now, now),
        )
        if db.execute("SELECT 1 FROM account_sessions WHERE guest_id=?", (guest[0],)).fetchone():
            raise ApiError(409, "CLAIM_PENDING", "此旧空间正在另一会话中等待确认。")
    token = token_urlsafe(32)
    digest = session_hash(token)
    created = db.execute(
        """INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at,guest_id,guest_expires_at)
                  VALUES(?,?,?,?,?,?)""",
        (digest, row["id"], now, now + LOGIN_SECONDS * 1000, *(guest or (None, None))),
    )
    if created.rowcount != 1:
        raise IntegrityError("account session was not stored")
    return token, identity(db, row["learner_id"], digest, now)


def logout(db: Connection, session: Session, now: int) -> tuple[str, dict, int]:
    # 被禁用者仍能主动退出，但不能通过退出读取其账号内容。
    if session.expected is not None:
        row = db.execute(
            """SELECT a.learner_id FROM account_sessions s JOIN accounts a ON a.id=s.account_id
                          WHERE s.token_hash=? UNION ALL SELECT learner_id FROM sessions WHERE token_hash=?""",
            (session.digest, session.digest),
        ).fetchone()
        if not row or row[0] != session.expected:
            raise ApiError(409, "SESSION_CHANGED", "当前身份已变化，请重新加载。")
    guest = guest_candidate(db, session.digest, now)
    _discard(db, session.digest)
    token, learner, seconds = new_guest(db, now, guest)
    return token, identity(db, learner, session_hash(token), now), seconds


def claim(db: Connection, session: Session, learner: str, now: int) -> tuple[str, dict]:
    account = require_account(db, learner)
    pending = guest_candidate(db, session.digest, now)
    if not pending:
        raise ApiError(409, "CLAIM_UNAVAILABLE", "旧空间归属尚未确认或会话已失效。")
    if populated(db, learner):
        raise ApiError(409, "CLAIM_CONFLICT", "两边都有记录，已保持各自独立。")
    old_id = pending[0]
    revoke(db, account["id"], now)
    db.execute("DELETE FROM sessions WHERE learner_id=?", (old_id,))
    db.execute("UPDATE accounts SET learner_id=? WHERE id=?", (old_id, account["id"]))
    audit(db, old_id, "SPACE_CLAIMED", account["id"], now, reason="确认关联本机旧学习空间")
    return sign_in(db, session, require_account(db, old_id), now, claiming=True)
