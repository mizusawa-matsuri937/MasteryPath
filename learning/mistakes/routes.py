"""一次人工确认提交错题、原始来源、第一版确认稿和首次练习轮次。"""

from sqlite3 import IntegrityError

from fastapi import APIRouter, Response

from server.assessment import require_point
from server.context import ApiError, Current, denied, identifier
from server.inputs import ObjectId

from . import records, views
from .schemas import Confirmation, Revision

router = APIRouter(prefix="/mistakes")


@router.get("")
def shelf(
    session: Current,
    scopeId: ObjectId | None = None,
    pointId: ObjectId | None = None,
    cause: str | None = None,
):
    with session.transaction() as (db, learner):
        return views.shelf(db, learner, scopeId, pointId, cause, session.services.clock())


@router.get("/source")
def source(
    session: Current,
    scopeId: ObjectId,
    questionId: ObjectId | None = None,
    attemptId: ObjectId | None = None,
):
    if questionId is None and attemptId is None:
        raise ApiError(422, "SOURCE_REQUIRED", "请指定原问题或作答。")
    with session.transaction() as (db, learner):
        now = session.services.clock()
        item = records.origin(db, learner, scopeId, questionId, attemptId, now)
        guard = records.protected(
            db, learner, scopeId, item, item.point, item.stem + "\n" + item.answer, now
        )
        return views.draft(item, scopeId, guard)


def _repeat(db, learner, data: Confirmation, source: records.Origin, now):
    if not data.clientId:
        return None
    row = db.execute(
        """SELECT m.id,m.scope_id,m.question_id,m.attempt_id,m.image_id,m.deleted_at,
                  r.point_id,r.stem,r.answer,r.cause
           FROM mistakes m JOIN mistake_revisions r ON r.mistake_id=m.id AND r.revision=1
           WHERE m.learner_id=? AND m.client_id=?""",
        (learner, data.clientId),
    ).fetchone()
    if not row:
        return None
    expected = {
        "scope_id": data.scopeId,
        "question_id": source.question,
        "attempt_id": source.attempt,
        "image_id": data.imageId,
        "point_id": data.pointId,
        "stem": data.stem,
        "answer": data.answer,
        "cause": data.cause,
    }
    if any(row[key] != value for key, value in expected.items()):
        raise ApiError(409, "CONFIRM_CONFLICT", "此确认标识已有不同的内容，请核对错题本后再试。")
    if row["deleted_at"] is not None:
        raise records.deleted()
    return views.detail(db, learner, row["id"], now)


@router.post("", status_code=201)
def confirm(session: Current, data: Confirmation):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        origin = records.origin(db, learner, data.scopeId, data.questionId, data.attemptId, now)
        repeat = _repeat(db, learner, data, origin, now)
        if repeat is not None:
            return repeat
        require_point(db, learner, data.scopeId, data.pointId)
        if data.imageId:
            if not db.execute(
                "SELECT 1 FROM mistake_images WHERE id=? AND learner_id=? AND scope_id=?",
                (data.imageId, learner, data.scopeId),
            ).fetchone():
                raise denied()
            if db.execute("SELECT 1 FROM mistakes WHERE image_id=?", (data.imageId,)).fetchone():
                raise ApiError(409, "IMAGE_USED", "这张照片已经用于已保存的错题。")
        key = identifier()
        created = db.execute(
            """INSERT INTO mistakes(
                 id,learner_id,scope_id,point_id,stem,answer,cause,source,question_id,attempt_id,
                 assignment_id,source_point_id,assignment_point_id,assignment_attempt_id,image_id,
                 client_id,confirmed_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                learner,
                data.scopeId,
                data.pointId,
                data.stem,
                data.answer,
                data.cause,
                origin.source(data.imageId),
                origin.question,
                origin.attempt,
                origin.assignment,
                origin.point or data.pointId,
                origin.assignment_point,
                origin.assignment_attempt,
                data.imageId,
                data.clientId,
                now,
                now,
            ),
        )
        if created.rowcount != 1:
            raise IntegrityError("未能创建错题。")
        records.record_revision(db, key)
        records.first_round(db, key, now)
        return views.detail(db, learner, key, now)


@router.get("/{mistake_id}")
def detail(mistake_id: ObjectId, session: Current):
    with session.transaction() as (db, learner):
        return views.detail(db, learner, mistake_id, session.services.clock())


@router.put("/{mistake_id}")
def revise(mistake_id: ObjectId, session: Current, data: Revision):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        row = records.require_mistake(db, learner, mistake_id, active=False)
        if row["deleted_at"] is not None:
            raise records.deleted()
        require_point(db, learner, row["scope_id"], data.pointId, active=row["point_id"] != data.pointId)
        if row["revision"] != data.revision:
            raise ApiError(409, "REVISION_CONFLICT", "错题已在另一端修改，请刷新后再编辑。")
        changed = db.execute(
            """UPDATE mistakes SET point_id=?,stem=?,answer=?,cause=?,updated_at=?,revision=revision+1
               WHERE id=?""",
            (data.pointId, data.stem, data.answer, data.cause, now, mistake_id),
        )
        if changed.rowcount != 1:
            raise IntegrityError("未能保存更正稿。")
        records.record_revision(db, mistake_id)
        return views.detail(db, learner, mistake_id, now)


@router.delete("/{mistake_id}", status_code=204)
def remove(mistake_id: ObjectId, session: Current):
    with session.transaction(write=True) as (db, learner):
        row = records.require_mistake(db, learner, mistake_id, active=False)
        if row["deleted_at"] is None:
            now = session.services.clock()
            removed = db.execute("UPDATE mistakes SET deleted_at=? WHERE id=?", (now, mistake_id))
            if removed.rowcount != 1:
                raise IntegrityError("未能撤销错题。")
            closed = db.execute(
                """UPDATE mistake_rounds SET status='CANCELLED',closed_at=?
                   WHERE mistake_id=? AND status='ACTIVE'""",
                (now, mistake_id),
            )
            if closed.rowcount != 1:
                raise IntegrityError("未能撤销当前练习轮次。")
    return Response(status_code=204)
