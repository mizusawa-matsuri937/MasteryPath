"""平台服务在验证一次性凭据及绑定关系后调用。这里没有接收外部账号标识的 HTTP 入口。"""

from sqlite3 import Connection, Row

from pydantic import TypeAdapter, ValidationError

from server.context import ApiError, Session, denied, identifier

from . import require_account
from .accounts import create_account, reset_login_failures
from .passwords import DisplayName
from .sessions import sign_in


def provision(db: Connection, display_name: str, now: int, *, confirmed: bool) -> str:
    """首次登录得到授权后，新账号与平台唯一绑定必须由调用方在同一事务写入。"""
    if confirmed is not True:
        raise ApiError(422, "CONFIRM_REQUIRED", "请确认首次登录建档。")
    try:
        name = TypeAdapter(DisplayName).validate_python(display_name, strict=True)
    except ValidationError:
        raise ApiError(422, "INVALID_DISPLAY_NAME", "请填写 1 至 60 个字符的有效显示名。") from None
    row = create_account(db, "wx_" + identifier(), name, None, now)
    return row["id"]


def _eligible(db: Connection, account_id: str, now: int) -> Row:
    row = db.execute("SELECT learner_id FROM accounts WHERE id=?", (account_id,)).fetchone()
    if not row:
        raise denied()
    account = require_account(db, row["learner_id"])
    if account["locked_until"] is not None and account["locked_until"] > now:
        raise ApiError(423, "ACCOUNT_LOCKED", "账号当前处于临时锁定，请稍后重试。")
    return account


def binding_target(db: Connection, session: Session, now: int, *, confirmed: bool) -> str:
    """关联已有账号只从已验证会话取目标，不信任客户端提供的用户或学习者编号。"""
    if confirmed is not True:
        raise ApiError(422, "CONFIRM_REQUIRED", "请确认关联当前账号。")
    account = require_account(db, session.learner(db))
    return _eligible(db, account["id"], now)["id"]


def establish(db: Connection, session: Session, verified_account_id: str, now: int) -> tuple[str, dict]:
    """仅接收平台换证后从服务端绑定表查得的内部账号。失败时不签发会话。"""
    if not db.in_transaction:
        raise RuntimeError("签发必须使用业务事务。")
    row = _eligible(db, verified_account_id, now)
    reset_login_failures(db, row["id"])
    return sign_in(db, session, row, now)
