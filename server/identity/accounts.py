"""普通注册和部署初始化共用一条创建路径。"""

from sqlite3 import Connection, Row

from server.context import ApiError, identifier, timestamp

from . import audit
from .passwords import Registration


def account_view(row: Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "displayName": row["display_name"],
        "isAdmin": bool(row["is_admin"]),
    }


def management_view(row: Row, now: int) -> dict:
    until = row["locked_until"]
    return account_view(row) | {
        "qualification": row["qualification"],
        "disabled": bool(row["disabled"]),
        "lockedUntil": timestamp(until) if until and until > now else None,
    }


def create(db: Connection, data: Registration, digest: str, now: int, *, admin: bool = False) -> Row:
    return create_account(db, data.username, data.displayName, digest, now, admin=admin)


def create_account(
    db: Connection,
    username: str,
    display_name: str,
    digest: str | None,
    now: int,
    *,
    admin: bool = False,
) -> Row:
    if not db.in_transaction or (admin and not digest):
        raise RuntimeError("账号初始化必须使用业务事务，管理员必须设置密码。")
    if db.execute("SELECT 1 FROM accounts WHERE username=?", (username,)).fetchone():
        raise ApiError(409, "USERNAME_TAKEN", "此账号名已使用。")
    learner, account = identifier(), identifier()
    db.execute("INSERT INTO learners(id,created_at) VALUES(?,?)", (learner, now))
    db.execute(
        """INSERT INTO accounts(id,learner_id,username,display_name,password_digest,is_admin,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
        (account, learner, username, display_name, digest, int(admin), now),
    )
    audit(
        db,
        learner,
        "ACCOUNT_CREATED",
        account,
        now,
        reason="部署初始化管理员" if admin else ("普通账号注册" if digest else "平台授权确认建档"),
        after={"isAdmin": admin},
    )
    return db.execute("SELECT * FROM accounts WHERE id=?", (account,)).fetchone()


def reset_login_failures(db: Connection, account_id: str) -> None:
    """验证成功时与新会话一起提交。认领或绑定本身不视为一次认证。"""
    stored = db.execute(
        """UPDATE accounts SET failures=0,failure_limit=NULL,lock_minutes=NULL,
                    locked_until=NULL WHERE id=? AND disabled=0""",
        (account_id,),
    )
    if stored.rowcount != 1:
        raise ApiError(503, "STORAGE_UNAVAILABLE", "登录状态暂时无法保存，请重试。")


def revoke(db: Connection, account_id: str, now: int) -> None:
    db.execute(
        "UPDATE account_sessions SET revoked_at=?,guest_id=NULL,guest_expires_at=NULL WHERE account_id=? AND revoked_at IS NULL",
        (now, account_id),
    )


APPLICATIONS = """SELECT t.id,t.account_id,t.status,t.proof_name,t.statement,t.submitted_at,t.decided_at,
                         t.reason,a.username,a.display_name
                  FROM teacher_applications t JOIN accounts a ON t.account_id=a.id"""


def application_view(row: Row) -> dict:
    return {
        "id": row["id"],
        "accountId": row["account_id"],
        "status": row["status"],
        "proofName": row["proof_name"],
        "username": row["username"],
        "displayName": row["display_name"],
        "statement": row["statement"],
        "submittedAt": timestamp(row["submitted_at"]),
        "decidedAt": timestamp(row["decided_at"]) if row["decided_at"] is not None else None,
        "reason": row["reason"],
    }
