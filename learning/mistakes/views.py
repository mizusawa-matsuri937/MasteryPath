"""显示本人确认稿及历史。原作业答案、导师回复和解析不复制到错题记录。"""

from sqlite3 import Connection

from server.assessment import get_attempt
from server.context import ApiError, denied, timestamp
from server.identity import require_account

from . import records
from .schemas import CAUSES


def draft(source: records.Origin, scope: str, restricted: bool) -> dict:
    result = {
        "scopeId": scope,
        "pointId": source.point,
        "stem": source.stem,
        "answer": source.answer,
        "restricted": restricted,
    }
    for key, value in (
        ("questionId", source.question),
        ("attemptId", source.attempt),
        ("assignmentId", source.assignment),
    ):
        if value:
            result[key] = value
    return result


def _fields(row):
    return {
        "pointId": row["point_id"],
        "pointName": row["point_name"],
        "stem": row["stem"],
        "answer": row["answer"],
        "cause": row["cause"],
        "revision": row["revision"],
    }


def _summary(db, row, now):
    result = {
        **_fields(row),
        "mistakeId": row["id"],
        "scopeId": row["scope_id"],
        "scopeName": row["scope_name"],
        "round": row["round"],
        "understoodCount": row["understood_count"],
        "source": row["source"],
        "confirmedAt": timestamp(row["confirmed_at"]),
        "updatedAt": timestamp(row["updated_at"]),
        "canPractice": bool(row["active"]),
        "restricted": records.restricted(db, row, now),
    }
    for key, column in (
        ("questionId", "question_id"),
        ("attemptId", "attempt_id"),
        ("assignmentId", "assignment_id"),
        ("imageId", "image_id"),
    ):
        if row[column]:
            result[key] = row[column]
    return result


_VIEW = """
   SELECT m.*,c.name AS scope_name,p.name AS point_name,p.active,r.round,r.understood_count
   FROM mistakes m JOIN courses c ON c.id=m.scope_id AND c.active=1
   JOIN course_members cm ON cm.course_id=c.id AND cm.learner_id=m.learner_id AND cm.role='STUDENT'
   JOIN points p ON p.id=m.point_id AND p.scope_id=c.id
   JOIN mistake_rounds r ON r.mistake_id=m.id AND r.status='ACTIVE'
   WHERE m.learner_id=:learner AND m.deleted_at IS NULL
"""


def shelf(
    db: Connection, learner: str, scope: str | None, point: str | None, cause: str | None, now: int
):
    require_account(db, learner)
    if scope:
        records.student(db, learner, scope)
    if cause is not None and cause not in (*CAUSES, "NONE"):
        raise ApiError(422, "INVALID_CAUSE", "请选择有效的错因。")
    rows = db.execute(
        _VIEW
        + """ AND (:scope IS NULL OR m.scope_id=:scope) AND (:point IS NULL OR m.point_id=:point)
            AND (:cause IS NULL OR m.cause=:cause OR (:cause='NONE' AND m.cause IS NULL))
            ORDER BY m.updated_at DESC,m.rowid DESC""",
        {"learner": learner, "scope": scope, "point": point, "cause": cause},
    )
    return {"items": [_summary(db, row, now) for row in rows]}


def _attempts(db, learner, mistake, now):
    output = []
    for item in db.execute(
        """SELECT id FROM attempts WHERE learner_id=? AND mistake_id=?
           ORDER BY issued_at DESC,rowid DESC LIMIT 30""",
        (learner, mistake),
    ):
        try:
            output.append(get_attempt(db, learner, item["id"], now))
        except ApiError as exc:
            if exc.code != "ANSWER_RESTRICTED":
                raise
    return output


def detail(db: Connection, learner: str, mistake_id: str, now: int) -> dict:
    require_account(db, learner)
    item = db.execute(_VIEW + " AND m.id=:id", {"learner": learner, "id": mistake_id}).fetchone()
    if not item:
        raise denied()
    revisions = db.execute(
        """SELECT r.*,p.name AS point_name FROM mistake_revisions r
           JOIN points p ON p.id=r.point_id AND p.scope_id=r.scope_id
           WHERE r.mistake_id=? ORDER BY r.revision DESC""",
        (mistake_id,),
    )
    return {
        **_summary(db, item, now),
        "history": [_fields(r) | {"changedAt": timestamp(r["changed_at"])} for r in revisions],
        "attempts": _attempts(db, learner, mistake_id, now),
    }
