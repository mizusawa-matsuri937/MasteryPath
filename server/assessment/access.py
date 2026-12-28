"""个人与教学范围的权限入口。所有判分和重发都按当前登录及原始作业重新计算权限。"""

from dataclasses import dataclass
from importlib.util import find_spec
from sqlite3 import Connection, Row

from server.context import ApiError, denied
from server.courses import require_course
from server.settings import values


@dataclass(frozen=True)
class Visibility:
    can_submit: bool
    can_explain: bool
    safe_direction: str | None = None


def require_scope(db: Connection, learner_id: str, scope_id: str, *, student: bool = False) -> str:
    row = db.execute("SELECT kind FROM scopes WHERE id=?", (scope_id,)).fetchone()
    if row and row["kind"] == "COURSE":
        require_course(db, learner_id, scope_id, roles=("STUDENT",) if student else None)
        return "COURSE"
    if (
        not row
        or not db.execute(
            "SELECT 1 FROM paths WHERE id=? AND owner_id=?", (scope_id, learner_id)
        ).fetchone()
    ):
        raise denied()
    return "PATH"


def require_point(
    db: Connection, learner_id: str, scope_id: str, point_id: str, *, active: bool = True
) -> Row:
    require_scope(db, learner_id, scope_id, student=True)
    row = db.execute("SELECT * FROM points WHERE id=? AND scope_id=?", (point_id, scope_id)).fetchone()
    if not row:
        raise denied()
    if active and not row["active"]:
        raise ApiError(409, "POINT_INACTIVE", "知识点已停用，只可查看历史记录。")
    return row


def course_policy():
    if not find_spec("learning.course"):
        raise ApiError(503, "COURSE_UNAVAILABLE", "当前课程规则不可用，请稍后重试。")
    from learning.course import policy

    return policy


def visibility(db: Connection, binding: Row | dict, now: int) -> Visibility:
    learner, scope = binding["learner_id"], binding["scope_id"]
    kind = require_scope(db, learner, scope, student=True)
    if kind == "COURSE":
        policy = course_policy()
        view = policy.visibility(db, binding, now)
        version = db.execute(
            "SELECT * FROM card_versions WHERE id=?", (binding["card_version"],)
        ).fetchone()
        if not version:
            raise denied()
        if binding["assignment_id"] is None and binding["mistake_id"] is None:
            if version["origin"] == "TEACHER":
                raise denied()
            # 后发布的同点提示作业也会限制先前无作业来源的题面、选项与已答历史。
            if not view.can_explain:
                raise ApiError(403, "ANSWER_RESTRICTED", "本知识点有受限作业，暂不可查看其他题卡。")
        if not view.can_explain:
            return Visibility(view.can_submit, False, policy.safe_hint(version))
        return view
    if (
        binding["assignment_id"] is not None
        or binding["mistake_id"] is not None
        or binding["source"] in ("ASSIGNMENT", "SIMILAR")
    ):
        raise denied()
    return Visibility(can_submit=True, can_explain=True)


def update_mistake(db: Connection, binding: Row, result: str, now: int) -> None:
    """仅在可判分且存在错题来源时，使用本次提交的同一连接执行。"""
    from learning.mistakes.records import advance

    advance(db, binding, result, now)


def threshold(db: Connection) -> float:
    """只影响下一次有效判分。"""
    return values(db)["masteryThreshold"]
