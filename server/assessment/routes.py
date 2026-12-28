from typing import Literal

from fastapi import APIRouter
from pydantic import ConfigDict, Field

from server.context import ApiError, Current
from server.inputs import Input, ObjectId
from server.workspace import require_path

from . import access
from .cards import issue
from .reading import get_attempt
from .submission import redeliver, reissue, submit

router = APIRouter()


class Submit(Input):
    # 原样保存答案。简答的空白归一仅用于判分，不覆盖实际提交内容。
    model_config = ConfigDict(str_strip_whitespace=False)
    attemptId: ObjectId
    answer: str = Field(max_length=4000)


class SelfCard(Input):
    pointId: ObjectId
    kind: Literal["SHORT"]
    stem: str = Field(max_length=4000)
    correctAnswer: str = Field(max_length=4000)
    explanation: str | None = Field(default=None, max_length=4000)


@router.post("/paths/{scope_id}/cards", status_code=201)
def self_card(scope_id: str, data: SelfCard, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_path(db, learner, scope_id)
        return issue(
            db,
            learner_id=learner,
            scope_id=scope_id,
            point_id=data.pointId,
            card=data.model_dump(exclude={"pointId"}),
            source="SELF",
            now=session.services.clock(),
        )


@router.post("/attempts/submit")
def submit_answer(data: Submit, session: Current):
    with session.transaction(write=True) as (db, learner):
        result = submit(db, learner, data.attemptId, data.answer, session.services.clock())
        pending = db.execute(
            "SELECT 1 FROM coach_outbox WHERE attempt_id=? AND delivered_at IS NULL", (data.attemptId,)
        ).fetchone()
    if pending:
        redeliver(session, data.attemptId)
        # 会话观察期间可能发生权限或期限变更，发回前重查。
        with session.transaction() as (db, learner):
            return get_attempt(db, learner, data.attemptId, session.services.clock())["feedback"]
    return result


@router.get("/attempts/{attempt_id}")
def read_attempt(attempt_id: str, session: Current):
    with session.transaction() as (db, learner):
        return get_attempt(db, learner, attempt_id, session.services.clock())


@router.get("/attempts")
def attempt_history(scopeId: str, pointId: str, session: Current):
    with session.transaction() as (db, learner):
        access.require_point(db, learner, scopeId, pointId, active=False)
        ids = db.execute(
            "SELECT id FROM attempts WHERE learner_id=? AND scope_id=? AND point_id=? ORDER BY issued_at DESC,rowid DESC",
            (learner, scopeId, pointId),
        )
        now = session.services.clock()
        items = []
        for row in ids:
            try:
                items.append(get_attempt(db, learner, row["id"], now))
            except ApiError as exc:
                if exc.code != "ANSWER_RESTRICTED":
                    raise
        return {"items": items}


@router.post("/attempts/{attempt_id}/retry", status_code=201)
def retry(attempt_id: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        return reissue(db, learner, attempt_id, session.services.clock())
