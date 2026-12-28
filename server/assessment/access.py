"""权限入口。个人路径在此核验，课程作业策略及错题轮次由相应子系统接入。"""

from dataclasses import dataclass
from sqlite3 import Connection, Row

from server.context import ApiError, denied
from server.settings import values


@dataclass(frozen=True)
class Visibility:
    can_submit: bool
    can_explain: bool


def require_scope(db: Connection, learner_id: str, scope_id: str) -> str:
    row = db.execute(
        "SELECT kind FROM paths WHERE id=? AND owner_id=?", (scope_id, learner_id)
    ).fetchone()
    if not row:
        raise denied()
    return row["kind"]


def require_point(
    db: Connection, learner_id: str, scope_id: str, point_id: str, *, active: bool = True
) -> Row:
    require_scope(db, learner_id, scope_id)
    row = db.execute("SELECT * FROM points WHERE id=? AND scope_id=?", (point_id, scope_id)).fetchone()
    if not row:
        raise denied()
    if active and not row["active"]:
        raise ApiError(409, "POINT_INACTIVE", "知识点已停用，只可查看历史记录。")
    return row


def visibility(db: Connection, binding: Row | dict, now: int) -> Visibility:
    """读取当前授权。调用方已校验本人和范围，尚未装配的受限来源一律拒绝。"""
    if (
        binding["assignment_id"] is not None
        or binding["mistake_id"] is not None
        or binding["source"] in ("ASSIGNMENT", "SIMILAR")
    ):
        raise denied()
    return Visibility(can_submit=True, can_explain=True)


def update_mistake(db: Connection, binding: Row, result: str, now: int) -> None:
    """仅在可判分且存在错题来源时，使用本次提交的同一连接执行。"""
    raise denied()


def threshold(db: Connection) -> float:
    """M3 配置读口。只影响下一次有效判分。"""
    return values(db)["masteryThreshold"]
