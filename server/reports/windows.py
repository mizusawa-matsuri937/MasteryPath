"""日期按北京时间解释。所有统计 SQL 使用整数毫秒左闭右开范围。"""

from dataclasses import dataclass
from datetime import date, timedelta
from sqlite3 import Connection

from server.context import ApiError, denied
from server.courses import require_course
from server.identity import require_account
from server.review.schedule import BEIJING_OFFSET, DAY

EPOCH = date(1970, 1, 1)


def local_day(ms: int) -> date:
    return EPOCH + timedelta(days=(ms + BEIJING_OFFSET) // DAY)


def _date(label: str) -> date:
    result = date.fromisoformat(label)
    if result.isoformat() != label:
        raise ValueError
    return result


@dataclass(frozen=True)
class Window:
    start: int
    end: int  # 截至当前毫秒，右侧不含
    now: int

    @classmethod
    def dates(cls, start: str, end: str, now: int) -> "Window":
        try:
            first, last = _date(start), _date(end)
            if not EPOCH <= first <= last <= local_day(now):
                raise ValueError
        except (ValueError, OverflowError):
            raise ApiError(
                422, "INVALID_RANGE", "请按年、月、日选择有效日期，结束日期不能晚于今天。"
            ) from None
        low = (first - EPOCH).days * DAY - BEIJING_OFFSET
        stop = ((last - EPOCH).days + 1) * DAY - BEIJING_OFFSET
        return cls(low, min(stop, now + 1), now)

    def labels(self) -> dict:
        return {"start": local_day(self.start).isoformat(), "end": local_day(self.end - 1).isoformat()}


def personal_scope(db: Connection, learner: str, scope: str) -> dict:
    require_account(db, learner)
    path = db.execute("SELECT topic FROM paths WHERE id=? AND owner_id=?", (scope, learner)).fetchone()
    if path:
        return {"id": scope, "name": path["topic"], "kind": "PATH", "role": "OWNER"}
    return _course(db, learner, scope, "STUDENT")


def _course(db: Connection, learner: str, scope: str, role: str) -> dict:
    require_course(db, learner, scope, roles=(role,))
    row = db.execute("SELECT name FROM courses WHERE id=?", (scope,)).fetchone()
    if not row:
        raise denied()
    return {"id": scope, "name": row["name"], "kind": "COURSE", "role": role}


def classroom_scope(db: Connection, learner: str, scope: str) -> dict:
    # 没有任何报表数据查询可以先于这个检查。
    return _course(db, learner, scope, "TEACHER")


def scopes(db: Connection, learner: str, now: int) -> dict:
    account = require_account(db, learner)
    items = [
        dict(row)
        for row in db.execute(
            """SELECT id,topic AS name,'PATH' AS kind,'OWNER' AS role FROM paths WHERE owner_id=?
           ORDER BY created_at DESC,rowid DESC""",
            (learner,),
        )
    ]
    items.extend(
        dict(row)
        for row in db.execute(
            """SELECT c.id,c.name,'COURSE' AS kind,m.role FROM course_members m
           JOIN courses c ON c.id=m.course_id
           WHERE m.learner_id=? AND c.active=1
             AND (m.role='STUDENT' OR (m.role='TEACHER' AND c.teacher_id=m.learner_id AND ?='APPROVED'))
           ORDER BY m.joined_at DESC,m.rowid DESC""",
            (learner, account["qualification"]),
        )
    )
    return {"items": items, "today": local_day(now).isoformat()}
