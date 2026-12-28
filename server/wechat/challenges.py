"""Short-lived, purpose-bound capabilities. The caller must recheck the session on each operation."""

from secrets import token_urlsafe
from sqlite3 import Connection, Row
from typing import Annotated

from pydantic import StringConstraints

from server.context import ApiError, Session, denied, session_hash, timestamp
from server.identity import audit, platform, require_account
from server.inputs import Input

from .adapter import WeChat
from .persistence import ensure_none, write_one

ChallengeId = Annotated[
    str, StringConstraints(min_length=32, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
]


class Code(Input):
    code: Annotated[str, StringConstraints(min_length=1, max_length=512, pattern=r"^[!-~]+$")]


def exchange(session: Session, gateway: WeChat, code: str) -> str:
    """Spend a single-use code first, perform the network call outside any transaction."""
    gateway.require_login()
    with session.transaction(write=True) as (db, _):
        now = session.services.clock()
        digest = session_hash(gateway.config.app_id + ":" + code)
        db.execute("DELETE FROM wechat_spent_codes WHERE expires_at<=?", (now,))
        if db.execute("SELECT 1 FROM wechat_spent_codes WHERE code_hash=?", (digest,)).fetchone():
            raise ApiError(409, "WECHAT_CODE_USED", "凭证已使用，请重新授权。")
        write_one(db, "INSERT INTO wechat_spent_codes VALUES(?,?)", (digest, now + 600_000))
    return gateway.exchange(code)


def current_account(db: Connection, learner_id: str) -> str | None:
    result = db.execute("SELECT id FROM accounts WHERE learner_id=?", (learner_id,)).fetchone()
    return result[0] if result else None


def binding(db: Connection, app: str, account_id: str) -> str | None:
    result = db.execute(
        "SELECT subject FROM wechat_bindings WHERE app_id=? AND account_id=?", (app, account_id)
    ).fetchone()
    return result[0] if result else None


def owner(db: Connection, app: str, subject: str) -> str | None:
    row = db.execute(
        "SELECT account_id FROM wechat_bindings WHERE app_id=? AND subject=?", (app, subject)
    ).fetchone()
    return row[0] if row else None


def conflict():
    return ApiError(409, "BINDING_CONFLICT", "当前账号或微信已有关联，请核对登录身份。")


def verify_link(db: Connection, app: str, account_id: str, subject: str):
    if binding(db, app, account_id) not in (None, subject) or owner(db, app, subject) not in (
        None,
        account_id,
    ):
        raise conflict()


def link(db: Connection, app: str, account_id: str, subject: str, now: int):
    verify_link(db, app, account_id, subject)
    if binding(db, app, account_id):
        return
    learner = db.execute("SELECT learner_id FROM accounts WHERE id=?", (account_id,)).fetchone()[0]
    require_account(db, learner)
    write_one(
        db,
        "INSERT INTO wechat_bindings(app_id,subject,account_id,bound_at) VALUES(?,?,?,?)",
        (app, subject, account_id, now),
    )
    audit(db, learner, "WECHAT_BOUND", account_id, now, reason="确认关联当前微信身份")


def target(db: Connection, session: Session, now: int) -> str:
    return platform.binding_target(db, session, now, confirmed=True)


def confirmed(value: bool):
    if not value:
        raise ApiError(422, "CONFIRM_REQUIRED", "请先确认本次操作。")


def create(
    db: Connection,
    session: Session,
    gateway: WeChat,
    purpose: str,
    now: int,
    *,
    subject: str | None = None,
    account_id: str | None = None,
    template_id: str | None = None,
) -> tuple[str, str]:
    gateway.require_login()
    # Supersede a stale challenge before displaying any replacement. Other
    # browsers have a different session digest and are unaffected.
    db.execute("DELETE FROM wechat_challenges WHERE expires_at<=?", (now,))
    db.execute(
        """UPDATE wechat_challenges SET status='CANCELLED',subject=NULL,pairing_hash=NULL
           WHERE owner_digest=? AND purpose=? AND status IN ('WAITING','APPROVED') AND purpose!='NEW'""",
        (session.digest, purpose),
    )
    if purpose == "NEW":
        db.execute(
            "DELETE FROM wechat_challenges WHERE owner_digest=? AND purpose='NEW'", (session.digest,)
        )
    ensure_none(
        db,
        """SELECT 1 FROM wechat_challenges
           WHERE owner_digest=? AND purpose=? AND status IN ('WAITING','APPROVED')""",
        (session.digest, purpose),
    )
    token = token_urlsafe(32)
    expiry = now + (300_000 if purpose == "GRANT" else 120_000)
    write_one(
        db,
        """INSERT INTO wechat_challenges(
             digest,app_id,purpose,owner_digest,subject,account_id,template_id,created_at,expires_at,status
           ) VALUES(?,?,?,?,?,?,?,?,?,'WAITING')""",
        (
            session_hash(token),
            gateway.config.app_id,
            purpose,
            session.digest,
            subject,
            account_id,
            template_id,
            now,
            expiry,
        ),
    )
    return token, timestamp(expiry)


def read(
    db: Connection,
    gateway: WeChat,
    token: str,
    now: int,
    *,
    purpose: str = "QR",
    owner_session: Session | None = None,
    allow_consumed: bool = False,
) -> Row:
    gateway.require_login()
    row = db.execute(
        "SELECT * FROM wechat_challenges WHERE digest=? AND app_id=?",
        (session_hash(token), gateway.config.app_id),
    ).fetchone()
    if not row or row["expires_at"] <= now:
        raise ApiError(410, purpose + "_EXPIRED", "本次授权已过期，请重新发起。")
    kinds = ("LOGIN", "BIND") if purpose == "QR" else (purpose,)
    if row["purpose"] not in kinds or (owner_session and row["owner_digest"] != owner_session.digest):
        raise denied()
    if row["status"] == "CANCELLED":
        raise ApiError(409, purpose + "_CANCELLED", "本次授权已取消，请重新发起。")
    if row["status"] == "CONSUMED" and not allow_consumed:
        raise ApiError(409, purpose + "_USED", "本次授权已完成，请返回原页面。")
    return row
