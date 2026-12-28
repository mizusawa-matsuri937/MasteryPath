"""UC-13D。发布时固定题版，列表和详情只展示当前角色获准的字段。"""

import json
from sqlite3 import Connection, Row

from fastapi import APIRouter
from pydantic import Field

from server.assessment import get_attempt, issue
from server.context import ApiError, Current, denied, identifier, timestamp
from server.courses import require_course
from server.identity import audit
from server.inputs import Input, Name, ObjectId
from server.review.schedule import parse_instant

from .policy import safe_hint, window

router = APIRouter()
_READ = ("TEACHER", "STUDENT")


class Extension(Input):
    deadline: str = Field(max_length=48)


class Publish(Extension):
    title: Name
    startsAt: str = Field(max_length=48)
    hintMode: bool = True
    cardVersions: list[ObjectId] = Field(min_length=1, max_length=1000)


class Enter(Input):
    cardVersion: ObjectId


def point_in_use(db: Connection, course_id: str, point_id: str, now: int) -> bool:
    """尚未开始的有效作业也须保留其知识点。目录修改与判断共用写事务。"""
    return (
        db.execute(
            """SELECT 1 FROM assignment_cards ac JOIN assignments a ON ac.assignment_id=a.id
           WHERE ac.scope_id=? AND ac.point_id=? AND a.deadline>? LIMIT 1""",
            (course_id, point_id, now),
        ).fetchone()
        is not None
    )


def _instant(value: str) -> int:
    try:
        return parse_instant(value)
    except ApiError:
        raise ApiError(422, "INVALID_DEADLINE", "请填写有效且带时区的开始、截止时间。") from None


def _require(db, learner, task_id, roles=_READ) -> tuple[Row, str]:
    task = db.execute("SELECT * FROM assignments WHERE id=?", (task_id,)).fetchone()
    if not task:
        raise denied()
    return task, require_course(db, learner, task["scope_id"], roles=roles)


def _status(task, now):
    if now < task["starts_at"]:
        return "UPCOMING"
    return "OPEN" if now < task["deadline"] else "CLOSED"


def _summary(db: Connection, task: Row, learner: str, role: str, now: int) -> dict:
    status = _status(task, now)
    total = db.execute(
        "SELECT count(*) FROM assignment_cards WHERE assignment_id=?", (task["id"],)
    ).fetchone()[0]
    answered = 0
    if role == "STUDENT":
        answered = db.execute(
            """SELECT count(DISTINCT t.card_version) FROM attempts t JOIN answers b ON t.id=b.attempt_id
               WHERE t.learner_id=? AND t.assignment_id=? AND t.source='ASSIGNMENT'""",
            (learner, task["id"]),
        ).fetchone()[0]
    return {
        "id": task["id"],
        "scopeId": task["scope_id"],
        "title": task["title"],
        "startsAt": timestamp(task["starts_at"]),
        "deadline": timestamp(task["deadline"]),
        "hintMode": bool(task["hint_mode"]),
        "status": status,
        "canSubmit": role == "STUDENT" and status == "OPEN",
        "canExtend": role == "TEACHER" and status != "CLOSED",
        "cardCount": total,
        "answeredCount": answered,
    }


def _latest(db, learner, task_id, card_version) -> str | None:
    row = db.execute(
        """SELECT id FROM attempts WHERE learner_id=? AND assignment_id=? AND card_version=?
           AND source='ASSIGNMENT' ORDER BY issued_at DESC,rowid DESC LIMIT 1""",
        (learner, task_id, card_version),
    ).fetchone()
    return row["id"] if row else None


def _card(db, task, learner, role, version, now) -> dict:
    attempt = _latest(db, learner, task["id"], version["id"]) if role == "STUDENT" else None
    saved = get_attempt(db, learner, attempt, now) if attempt else {"card": None, "feedback": None}
    explain = role == "TEACHER" or window(task, now, saved["feedback"] is not None).can_explain
    item = {
        **saved,
        "cardVersion": version["id"],
        "pointId": version["point_id"],
        "pointName": version["point_name"],
        "kind": version["kind"],
        "stem": version["stem"],
        "options": json.loads(version["options"]),
        "canExplain": explain,
    }
    if explain:
        for key, col in (
            ("direction", "direction"),
            ("correctAnswer", "correct_answer"),
            ("explanation", "explanation"),
        ):
            if version[col]:
                item[key] = version[col]
    else:
        item["direction"] = safe_hint(version)
    return item


def _detail(db: Connection, task_id: str, learner: str, now: int) -> dict:
    task, role = _require(db, learner, task_id)
    entry = _summary(db, task, learner, role, now)
    versions = []
    if role == "TEACHER" or now >= task["starts_at"]:
        versions = db.execute(
            """SELECT v.*,p.name AS point_name FROM assignment_cards ac
               JOIN card_versions v ON v.id=ac.card_version JOIN points p ON p.id=ac.point_id
               WHERE ac.assignment_id=? ORDER BY ac.ordinal""",
            (task_id,),
        )
    extensions = db.execute(
        "SELECT * FROM assignment_extensions WHERE assignment_id=? ORDER BY old_deadline", (task_id,)
    )
    return {
        **entry,
        "serverNow": timestamp(now),
        "cards": [_card(db, task, learner, role, row, now) for row in versions],
        "extensions": [
            {
                "previousDeadline": timestamp(r["old_deadline"]),
                "deadline": timestamp(r["new_deadline"]),
                "changedAt": timestamp(r["changed_at"]),
            }
            for r in extensions
        ],
    }


@router.get("/courses/{course_id}/assignments")
def list_assignments(course_id: str, session: Current):
    with session.transaction() as (db, learner):
        role = require_course(db, learner, course_id, roles=_READ)
        now = session.services.clock()
        tasks = db.execute(
            """SELECT * FROM assignments WHERE scope_id=?
               ORDER BY deadline<=?, CASE WHEN deadline>? THEN deadline ELSE -deadline END, id""",
            (course_id, now, now),
        )
        return {
            "serverNow": timestamp(now),
            "items": [_summary(db, t, learner, role, now) for t in tasks],
        }


@router.get("/assignments/{assignment_id}")
def read_assignment(assignment_id: str, session: Current):
    with session.transaction() as (db, learner):
        return _detail(db, assignment_id, learner, session.services.clock())


@router.post("/courses/{course_id}/assignments", status_code=201)
def publish(course_id: str, data: Publish, session: Current):
    from .bank import require_publishable

    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course_id, roles=("TEACHER",))
        now = session.services.clock()
        start, end = _instant(data.startsAt), _instant(data.deadline)
        if end <= max(start, now):
            raise ApiError(422, "INVALID_DEADLINE", "截止时间必须晚于开始时间和当前时间。")
        if len(set(data.cardVersions)) != len(data.cardVersions):
            raise ApiError(422, "INVALID_ASSIGNMENT", "请勿在同一份作业中重复选择同一题版。")
        task_id = identifier()
        versions = [require_publishable(db, course_id, key) for key in data.cardVersions]
        db.execute(
            """INSERT INTO assignments(id,scope_id,title,starts_at,deadline,hint_mode,published_at,published_by)
               VALUES (?,?,?,?,?,?,?,?)""",
            (task_id, course_id, data.title, start, end, data.hintMode, now, learner),
        )
        db.executemany(
            """INSERT INTO assignment_cards(scope_id,assignment_id,card_version,point_id,ordinal)
               VALUES(?,?,?,?,?)""",
            ((course_id, task_id, v["id"], v["point_id"], i) for i, v in enumerate(versions, 1)),
        )
        audit(
            db,
            learner,
            "ASSIGNMENT_PUBLISHED",
            task_id,
            now,
            reason="发布本班作业",
            after={
                "startsAt": timestamp(start),
                "deadline": timestamp(end),
                "hintMode": data.hintMode,
                "cardCount": len(versions),
            },
        )
        return _detail(db, task_id, learner, now)


@router.post("/assignments/{assignment_id}/extend")
def extend(assignment_id: str, data: Extension, session: Current):
    with session.transaction(write=True) as (db, learner):
        task, _ = _require(db, learner, assignment_id, roles=("TEACHER",))
        now = session.services.clock()
        if now >= task["deadline"]:
            raise ApiError(409, "ASSIGNMENT_CLOSED", "作业已截止，不能再延期。")
        end = _instant(data.deadline)
        if end <= task["deadline"]:
            raise ApiError(422, "INVALID_DEADLINE", "新截止时间必须晚于当前截止时间。")
        db.execute(
            """INSERT INTO assignment_extensions(assignment_id,changed_by,changed_at,old_deadline,new_deadline)
               VALUES(?,?,?,?,?)""",
            (assignment_id, learner, now, task["deadline"], end),
        )
        audit(
            db,
            learner,
            "ASSIGNMENT_EXTENDED",
            assignment_id,
            now,
            reason="延长本班作业期限",
            before={"deadline": timestamp(task["deadline"])},
            after={"deadline": timestamp(end)},
        )
        return _detail(db, assignment_id, learner, now)


@router.post("/assignments/{assignment_id}/attempts", status_code=201)
def enter(assignment_id: str, data: Enter, session: Current):
    with session.transaction(write=True) as (db, learner):
        task, _ = _require(db, learner, assignment_id, roles=("STUDENT",))
        now = session.services.clock()
        if not window(task, now, submitted=False).can_submit:
            raise ApiError(409, "SUBMISSION_CLOSED", "当前不在作答时段，请查看作业详情。")
        selected = db.execute(
            "SELECT point_id FROM assignment_cards WHERE assignment_id=? AND card_version=?",
            (assignment_id, data.cardVersion),
        ).fetchone()
        if not selected:
            raise denied()
        existing = _latest(db, learner, assignment_id, data.cardVersion)
        if existing:
            return get_attempt(db, learner, existing, now)
        card = issue(
            db,
            learner_id=learner,
            scope_id=task["scope_id"],
            point_id=selected["point_id"],
            assignment_id=assignment_id,
            source="ASSIGNMENT",
            card={"cardVersion": data.cardVersion},
            now=now,
        )
        return {"card": card, "feedback": None}
