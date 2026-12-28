"""每个操作重验本班当前关系，不从其他班级或管理员身份继承权限。"""

from collections.abc import Collection
from sqlite3 import Connection

from server.context import denied
from server.identity import require_account


def require_course(
    db: Connection, learner_id: str, scope_id: str, *, roles: Collection[str] | None = None
) -> str:
    user = require_account(db, learner_id)
    row = db.execute(
        """SELECT m.role,c.teacher_id FROM course_members m JOIN courses c ON c.id=m.course_id
           WHERE c.active=1 AND m.course_id=? AND m.learner_id=?""",
        (scope_id, learner_id),
    ).fetchone()
    if not row or (roles is not None and row["role"] not in roles):
        raise denied()
    if row["role"] == "TEACHER" and (
        row["teacher_id"] != learner_id or user["qualification"] != "APPROVED"
    ):
        raise denied()
    return row["role"]
