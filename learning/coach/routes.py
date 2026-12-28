"""成对短事务保护一次真实引导。模型和资料检索不持有写锁。"""

from __future__ import annotations

from dataclasses import dataclass
from sqlite3 import Connection, Error, Row

from fastapi import APIRouter
from pydantic import Field

from learning.providers.remote import ProviderError
from learning.tutor import cards, shared
from server.context import ApiError, Current, Session, identifier
from server.http import error
from server.inputs import Input, ObjectId

from . import decision, state, views

router = APIRouter(prefix="/coach/runs")


class Start(Input):
    scopeId: ObjectId
    pointId: ObjectId
    assignmentId: ObjectId | None = None
    attemptId: ObjectId | None = None


class Advance(Input):
    expectedStep: int = Field(ge=0, le=12)


@dataclass(frozen=True)
class Snapshot:
    run: Row
    point: dict
    hint: str | None


def parameters(db: Connection) -> tuple[float, int]:
    """运行开始时固定目标与上限。后续参数变更不影响已有运行。"""
    from server import settings

    values = settings.values(db)
    return values["masteryThreshold"], values["coachSteps"]


def refresh(db: Connection, run: Row, now: int) -> Snapshot | None:
    """先核对运行绑定的原始来源。失权只记录终止状态，不将旧内容返回。"""
    learner, scope, point_id = run["learner_id"], run["scope_id"], run["point_id"]
    try:
        point = shared.require_point(db, learner, scope, point_id, active=False)
        auth = shared.authorize(
            db,
            learner,
            scope,
            point_id,
            run["assignment_id"],
            run["context_attempt_id"],
            now,
            active=bool(point["active"]) and run["status"] in state.ACTIVE,
        )
    except ApiError as exc:
        if exc.code != "ACCESS_DENIED" and exc.status != 403:
            raise
        state.finish(db, run, "FAILED", "ACCESS_DENIED", now)
        return None
    if run["status"] in state.ACTIVE:
        run = state.reconcile(db, run, now)
        if not point["active"]:
            run = state.finish(db, run, "FAILED", "POINT_INACTIVE", now)
        elif run["status"] == "WAITING_ANSWER":
            pending = db.execute(
                "SELECT attempt_id FROM coach_steps WHERE run_id=? AND number=?",
                (run["id"], run["step_count"]),
            ).fetchone()
            if auth["restricted"] or not views.submission(db, run, pending["attempt_id"], now):
                # 等待中的自由练习受新作业限制，不能再展示原题或等待一份不允许提交的答案。
                run = state.finish(db, run, "FAILED", "ACCESS_DENIED", now)
        elif run["status"] == "RUNNING":
            # 其他入口的有效作答也可能使同一知识点达标，但不能代替本轮等待的答案。
            changed = run["mastery"] != point["mastery"]
            if changed:
                db.execute("UPDATE coach_runs SET mastery=? WHERE id=?", (point["mastery"], run["id"]))
                run = state.read(db, learner, run["id"])
            run = state.check_end(db, run, now, graded=changed or point["mastered"])
    return Snapshot(run, point, views.guidance(auth))


def forbidden():
    # 返回响应而非抛出异常，使本次写事务中的失权记录也能提交。
    return error(403, "ACCESS_DENIED", "当前范围不可访问。")


@router.post("")
def start(data: Start, session: Current):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        run = db.execute(
            """SELECT * FROM coach_runs WHERE learner_id=? AND scope_id=? AND point_id=?
               AND status IN ('RUNNING','WAITING_ANSWER')""",
            (learner, data.scopeId, data.pointId),
        ).fetchone()
        current = refresh(db, run, now) if run else None
        if run and not current:
            return forbidden()
        auth = shared.authorize(
            db,
            learner,
            data.scopeId,
            data.pointId,
            data.assignmentId,
            data.attemptId,
            now,
        )
        if current:
            if (
                auth["assignmentId"] != current.run["assignment_id"]
                or data.attemptId != current.run["context_attempt_id"]
            ):
                return error(
                    409, "COACH_SOURCE_CONFLICT", "该知识点已有其他来源的练习，请先继续或结束它。"
                )
            return views.view(db, current.run, current.hint, now)
        point = shared.require_point(db, learner, data.scopeId, data.pointId)
        if point["mastered"]:
            raise ApiError(409, "POINT_MASTERED", "该知识点已掌握，可以继续自主练习。")
        shared.consume(db, learner, now, "COACH")
        target, max_steps = parameters(db)
        run = state.create(
            db,
            learner,
            data.scopeId,
            data.pointId,
            now,
            point["mastery"],
            auth["assignmentId"],
            data.attemptId,
            target=target,
            max_steps=max_steps,
        )
        return views.view(db, run, views.guidance(auth), now)


@router.get("")
def history(scopeId: str, pointId: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        runs = db.execute(
            """SELECT * FROM coach_runs WHERE learner_id=? AND scope_id=? AND point_id=?
               ORDER BY created_at DESC,rowid DESC""",
            (learner, scopeId, pointId),
        ).fetchall()
        if not runs:
            shared.require_point(db, learner, scopeId, pointId, active=False)
        items = []
        for run in runs:
            current = refresh(db, run, now)
            if not current:
                return forbidden()
            items.append(views.view(db, current.run, current.hint, now))
        return {"items": items}


@router.get("/{run_id}")
def restore(run_id: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        current = refresh(db, state.read(db, learner, run_id), now)
        if not current:
            return forbidden()
        return views.view(db, current.run, current.hint, now)


@router.post("/{run_id}/stop")
def stop(run_id: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        current = refresh(db, state.read(db, learner, run_id), now)
        if not current:
            return forbidden()
        run = state.finish(db, current.run, "STOPPED", "USER_STOPPED", now)
        return views.view(db, run, current.hint, now)


def issue_quiz(db: Connection, run: Row, now: int, proposed: dict | None, text: str) -> Row:
    # 签发失败时回滚已登记的候选版本，运行另留失败原因。
    db.execute("SAVEPOINT coach_quiz")
    try:
        public = cards.issue_generated(
            db,
            learner_id=run["learner_id"],
            scope_id=run["scope_id"],
            point_id=run["point_id"],
            assignment_id=run["assignment_id"],
            source="COACH",
            run_id=run["id"],
            now=now,
            card=proposed,
        )
        return state.append(db, run, now, "QUIZ", text, card=public)
    except ApiError as exc:
        db.execute("ROLLBACK TO coach_quiz")
        if exc.status == 403:
            return state.finish(db, run, "FAILED", "ACCESS_DENIED", now)
        return state.finish(db, run, "FAILED", "INVALID_CARD", now)
    finally:
        db.execute("RELEASE coach_quiz")


def record(db: Connection, current: Snapshot, now: int, step: decision.Decision) -> Row:
    run = current.run
    if current.hint:
        step = decision.restricted_step(run["step_count"], current.hint)
    elif views.protected(db, run, step.text, now):
        step = decision.restricted_step(run["step_count"], decision.RESTRICTED_HINT)
    if step.action == "QUIZ":
        return issue_quiz(db, run, now, step.card, step.text)
    if step.action == "REVIEW":
        wrong = views.recent_wrong(db, run, now)
        if not wrong:
            return state.append(db, run, now, "HINT", step.text)
        return state.append(db, run, now, "REVIEW", step.text, review_id=wrong["attemptId"])
    if step.action == "SEARCH":
        hits = shared.current_hits(db, run["learner_id"], run["scope_id"], step.hits or [], now)
        if not hits:
            return state.append(
                db, run, now, "EXPLAIN", "资料库中未找到相关内容，以下讲解未引用资料。\n" + step.text
            )
        method = "关键词检索" if step.method == "KEYWORD" else "向量检索"
        return state.append(db, run, now, "SEARCH", method, chunk_id=hits[0]["chunkId"])
    return state.append(db, run, now, step.action, step.text)


@router.post("/{run_id}/step")
def advance(run_id: str, session: Current, data: Advance):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        original = state.read(db, learner, run_id)
        current = refresh(db, original, now)
        if not current:
            return forbidden()
        run = current.run
        expected = data.expectedStep
        if expected > run["step_count"]:
            return error(409, "STEP_CONFLICT", "练习进度与当前页面不一致，请重新读取。")
        if (
            original["status"] != "RUNNING"
            or run["status"] != "RUNNING"
            or expected < run["step_count"]
            or (run["ticket"] and run["expires_at"] > now)
        ):
            return views.view(db, run, current.hint, now)
        shared.consume(db, learner, now, "COACH")
        request = views.context(db, run, current.point, current.hint, now)
        chat = None if current.hint else shared.get_chat(db)
        ticket = identifier()
        # 进程异常退出时允许超时后重新决策，迟到的响应不会写入第二步。
        db.execute(
            "UPDATE coach_runs SET ticket=?,expires_at=? WHERE id=?", (ticket, now + 30_000, run_id)
        )

    def check():
        # 模型给出动作建议后，出题或检索是新的外部调用。旧会话、过期决策不能再次发出。
        with session.transaction() as (db, learner):
            active = state.read(db, learner, run_id)
            if active["ticket"] != ticket:
                raise decision.DecisionFailed("ACCESS_DENIED")
            auth = shared.authorize(
                db,
                learner,
                active["scope_id"],
                active["point_id"],
                active["assignment_id"],
                active["context_attempt_id"],
                session.services.clock(),
            )
            if auth["restricted"]:
                raise shared.restricted_error()

    try:
        result = decision.decide(session, request, chat, check)
    except decision.DecisionFailed as exc:
        result = str(exc)
    except ProviderError:
        result = "MODEL_UNAVAILABLE"
    except ApiError as exc:
        result = "ACCESS_DENIED" if exc.status in {401, 403} else "MODEL_UNAVAILABLE"

    try:
        return apply_decision(session, run_id, ticket, request, result)
    except Error:
        # 本次写入的题卡与步骤已经一起撤销。释放自己的预约，使下一次请求可立即重试。
        with session.transaction(write=True) as (db, learner):
            db.execute(
                "UPDATE coach_runs SET ticket=NULL,expires_at=NULL WHERE id=? AND learner_id=? AND ticket=?",
                (run_id, learner, ticket),
            )
        raise


def apply_decision(
    session: Session,
    run_id: str,
    ticket: str,
    request: decision.Context,
    result: decision.Decision | str,
):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        current = refresh(db, state.read(db, learner, run_id), now)
        if not current:
            return forbidden()
        run = current.run
        if run["status"] == "RUNNING" and run["ticket"] == ticket:
            if current.hint:
                result = decision.restricted_step(run["step_count"], current.hint)
            if isinstance(result, str):
                run = state.finish(db, run, "FAILED", result, now)
            elif (
                current.point["name"] != request.point_name
                or current.point["type"] != request.point_type
            ):
                db.execute("UPDATE coach_runs SET ticket=NULL,expires_at=NULL WHERE id=?", (run_id,))
                return error(409, "POINT_CHANGED", "知识点已修订，请重新获取下一步。")
            else:
                run = record(db, current, now, result)
            if run["reason"] == "ACCESS_DENIED":
                return forbidden()
        return views.view(db, run, current.hint, now)
