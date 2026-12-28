"""每个受保护操作在自己的读写快照中校验。账号角色与学习者身份不互相推导。"""

import json
from sqlite3 import Connection, IntegrityError, Row

from server.context import ApiError, denied, identifier


def require_account(db: Connection, learner_id: str) -> Row:
    row = db.execute(
        """SELECT id,learner_id,username,display_name,is_admin,disabled,qualification,locked_until
           FROM accounts WHERE learner_id=?""",
        (learner_id,),
    ).fetchone()
    if not row:
        raise ApiError(401, "LOGIN_REQUIRED", "请先登录账号。")
    if row["disabled"]:
        raise ApiError(403, "ACCOUNT_DISABLED", "账号已被禁用，请联系管理员。")
    return row


def require_admin(db: Connection, learner_id: str) -> Row:
    row = require_account(db, learner_id)
    if not row["is_admin"]:
        raise denied()
    return row


def audit(
    db: Connection,
    learner_id: str,
    action: str,
    target: str,
    now: int,
    *,
    reason: str,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    """业务变更与审计共用一次提交。调用方仅传入允许进入审计的结构化摘要。"""
    if not db.in_transaction:
        raise RuntimeError("审计需要显式事务。")
    actor = require_account(db, learner_id)

    def details(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False) if value is not None else None

    inserted = db.execute(
        """INSERT INTO audit_events(id,actor_id,action,target,created_at,reason,before_json,after_json)
           VALUES(?,?,?,?,?,?,?,?)""",
        (identifier(), actor["id"], action, target, now, reason, details(before), details(after)),
    )

    if inserted.rowcount != 1:
        raise IntegrityError("未能记录审计事件。")


def notify(db: Connection, account_id: str, title: str, message: str, now: int) -> None:
    inserted = db.execute(
        "INSERT INTO notifications(id,account_id,title,message,created_at) VALUES(?,?,?,?,?)",
        (identifier(), account_id, title, message, now),
    )

    if inserted.rowcount != 1:
        raise IntegrityError("未能写入通知。")
