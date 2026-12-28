"""课程题库。上传与解析在写事务外，确认时重读权限、目录和整批判分依据。"""

import json
from collections.abc import Iterator
from itertools import islice
from sqlite3 import Connection, Row

from fastapi import APIRouter, Response, UploadFile
from pydantic import ValidationError

from server.assessment import cards
from server.context import ApiError, Current, denied, identifier
from server.courses import require_course
from server.identity import audit
from server.inputs import Input, ObjectId

from .bank_excel import MAX_UPLOAD, MEDIA_TYPE, TEMPLATE, read_rows
from .bank_input import Points, Question
from .catalog import EDITORS, revision

router = APIRouter(prefix="/courses/{course_id}/bank")
PREVIEW_TTL = 30 * 60 * 1000


class Confirm(Input):
    previewId: ObjectId


_VERSIONS = """
    SELECT v.*,p.active AS point_active,p.name AS point_name,successor.card_version AS successor
    FROM card_versions v JOIN bank_versions b ON b.card_version=v.id
    JOIN points p ON p.scope_id=v.scope_id AND p.id=v.point_id
    LEFT JOIN bank_versions successor ON successor.previous_version=b.card_version
    WHERE v.scope_id=:course AND v.origin='TEACHER'
"""


def require_publishable(db: Connection, course_id: str, card_version: str) -> Row:
    """发布方在同一事务先验任课身份。仅新发布时查最新题版，旧作业始终按已绑定原版签发。"""
    row = db.execute(
        _VERSIONS + " AND v.id=:version", {"course": course_id, "version": card_version}
    ).fetchone()
    if row is None:
        raise denied()
    if row["successor"] or not row["point_active"] or row["status"] != "ACTIVE":
        raise ApiError(409, "CARD_UNAVAILABLE", "题目已修订或知识点已停用，请刷新题库后重试。")
    return row


def select_versions(
    db: Connection, learner_id: str, course_id: str, point_id: str, *, now: int, limit: int = 3
) -> list[str]:
    """UC-15 的服务器端候选标识。签发仍须绑定错题、原作业及本人，再交统一权限策略检查。"""
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ApiError(422, "INVALID_LIMIT", "每次可抽取 1 至 3 题。")
    versions = available_versions(db, learner_id, course_id, point_id, now=now)
    return [row["id"] for row in islice(versions, limit)]


def available_versions(
    db: Connection, learner_id: str, course_id: str, point_id: str, *, now: int
) -> Iterator[Row]:
    """同类题按需读取。剔除原题、受限题等候选后再计数，避免过早认定题库不足。"""
    require_course(db, learner_id, course_id, roles=("STUDENT",))
    if not db.execute(
        "SELECT 1 FROM points WHERE scope_id=? AND id=? AND active=1", (course_id, point_id)
    ).fetchone():
        raise denied()
    # 正在作业中的题及其后续修订均不用于同类题，避免旧题换版后再次抽中。
    return iter(
        db.execute(
            """WITH RECURSIVE reserved(version) AS (
                SELECT ac.card_version FROM assignment_cards ac JOIN assignments a ON a.id=ac.assignment_id
                WHERE ac.scope_id=:course AND a.deadline>:now
                UNION SELECT b.card_version FROM bank_versions b JOIN reserved r ON b.previous_version=r.version
            )"""
            + _VERSIONS
            + """ AND v.point_id=:point AND v.status='ACTIVE' AND successor.card_version IS NULL
                AND v.id NOT IN (SELECT version FROM reserved)
                AND NOT EXISTS (
                    SELECT 1 FROM learning_reports report
                    WHERE report.learner_id=:learner AND report.scope_id=:course AND report.version=v.id
                      AND report.attempt_id IS NOT NULL AND report.status!='RESOLVED'
                )
                ORDER BY random()""",
            {"course": course_id, "now": now, "point": point_id, "learner": learner_id},
        )
    )


def _view(row: Row) -> dict:
    return {
        "cardVersion": row["id"],
        "pointId": row["point_id"],
        "pointName": row["point_name"],
        "active": bool(row["point_active"] and row["status"] == "ACTIVE"),
        "kind": row["kind"],
        "stem": row["stem"],
        "options": json.loads(row["options"]),
        "correctAnswer": row["correct_answer"],
        "explanation": row["explanation"],
        "direction": row["direction"],
    }


def _register(
    db: Connection, learner: str, course: str, now: int, question: Question, previous: str | None = None
) -> dict:
    point = db.execute(
        "SELECT name,active FROM points WHERE id=? AND scope_id=?", (question.pointId, course)
    ).fetchone()
    if not point:
        raise denied()
    if not point["active"]:
        raise ApiError(409, "POINT_INACTIVE", "该知识点已停用，请重新选择。")
    content = question.validated()
    version = cards.register(
        db,
        learner_id=learner,
        scope_id=course,
        point_id=question.pointId,
        card=content,
        origin="TEACHER",
        now=now,
    )
    db.execute(
        "INSERT INTO bank_versions(card_version,previous_version) VALUES (?,?)", (version, previous)
    )
    return {
        "cardVersion": version,
        "pointId": question.pointId,
        "pointName": point["name"],
        "active": True,
        **content,
    }


@router.get("")
def read_bank(course_id: str, session: Current):
    with session.transaction() as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        rows = db.execute(
            _VERSIONS + " AND successor.card_version IS NULL ORDER BY v.created_at DESC,v.rowid",
            {"course": course_id},
        )
        return {"items": [_view(row) for row in rows]}


@router.post("", status_code=201)
def add_question(course_id: str, data: Question, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        now = session.services.clock()
        item = _register(db, learner, course_id, now, data)
        audit(db, learner, "BANK_ADD", course_id, now, reason="新增课程题目", after={"count": 1})
        return item


@router.put("/{card_version}")
def revise_question(course_id: str, card_version: str, data: Question, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        require_publishable(db, course_id, card_version)
        now = session.services.clock()
        item = _register(db, learner, course_id, now, data, card_version)
        audit(db, learner, "BANK_REVISE", course_id, now, reason="修订课程题目", after={"count": 1})
        return item


@router.get("/template")
def template(course_id: str, session: Current):
    with session.transaction() as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        return Response(
            TEMPLATE.read_bytes(),
            media_type=MEDIA_TYPE,
            headers={"Content-Disposition": 'attachment; filename="question-bank-template.xlsx"'},
        )


def _validate_rows(db: Connection, course: str, rows: dict, errors: dict) -> list[dict]:
    points = Points(db, course)
    items = []
    for number, row in rows.items():
        try:
            items.append({"row": number, **points.from_row(row)})
        except ApiError as exc:
            errors[number] = exc.message
    return items


@router.post("/preview")
def preview_questions(course_id: str, file: UploadFile, session: Current):
    with session.transaction() as (db, owner):
        require_course(db, owner, course_id, roles=EDITORS)
    rows, errors = read_rows(file.filename or "", file.file.read(MAX_UPLOAD + 1))
    with session.transaction(write=True) as (db, learner):
        if learner != owner:
            raise denied()
        require_course(db, learner, course_id, roles=EDITORS)
        items = _validate_rows(db, course_id, rows, errors)
        if errors:
            return {
                "valid": False,
                "items": [],
                "previewId": None,
                "errors": [{"row": i, "message": errors[i]} for i in sorted(errors)],
            }
        now, preview = session.services.clock(), identifier()
        # 每人每课只保留最近一次有效预检。无错误才暂存，不把答题依据写入审计。
        db.execute("DELETE FROM bank_previews WHERE expires_at<=?", (now,))
        db.execute("DELETE FROM bank_previews WHERE learner_id=? AND course_id=?", (learner, course_id))
        db.execute(
            """INSERT INTO bank_previews(id,learner_id,course_id,revision,expires_at,items)
               VALUES (?,?,?,?,?,?)""",
            (
                preview,
                learner,
                course_id,
                revision(db, course_id),
                now + PREVIEW_TTL,
                json.dumps(items, ensure_ascii=False),
            ),
        )
        return {"valid": True, "errors": [], "items": items, "previewId": preview}


@router.post("/confirm", status_code=201)
def confirm_questions(course_id: str, data: Confirm, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        now = session.services.clock()
        draft = db.execute("SELECT * FROM bank_previews WHERE id=?", (data.previewId,)).fetchone()
        if draft and (draft["learner_id"] != learner or draft["course_id"] != course_id):
            raise denied()
        if not draft or draft["expires_at"] <= now:
            raise ApiError(409, "PREVIEW_EXPIRED", "预览已过期或已使用，请检查题库后重新上传。")
        if draft["revision"] != revision(db, course_id):
            raise ApiError(409, "REVISION_CONFLICT", "课程目录已更改，请重新预检。")
        items = []
        for row in json.loads(draft["items"]):
            try:
                question = Question.model_validate(
                    {k: v for k, v in row.items() if k not in ("pointName", "row")}
                )
            except (ValidationError, AttributeError) as exc:
                raise ApiError(409, "INVALID_PREVIEW", "预检内容异常，请重新上传。") from exc
            items.append(_register(db, learner, course_id, now, question))
        db.execute("DELETE FROM bank_previews WHERE id=?", (data.previewId,))
        audit(
            db,
            learner,
            "BANK_IMPORT",
            course_id,
            now,
            reason="导入课程题库",
            after={"count": len(items)},
        )
        return {"items": items}
