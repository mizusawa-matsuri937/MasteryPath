"""UC-04 的唯一写入口。网络调用与教练观察均不参与判分事务。"""

from sqlite3 import Connection, IntegrityError, Row

from server.context import ApiError, Session
from server.inputs import has_content
from server.review import schedule, snapshot

from . import access
from .cards import grade, issue, load_version, require_submission, unavailable
from .reading import acknowledge, feedback, owned_attempt, saved_event


def _persist(db: Connection, binding: Row, answer: str, result: str, now: int) -> Row:
    key = (binding["learner_id"], binding["scope_id"], binding["point_id"])
    previous = snapshot(db, *key)
    plan = None
    if result != "ungraded":
        plan = schedule.plan(previous, result, now, access.threshold(db))
        mastery, threshold, due = plan.mastery, plan.threshold, plan.due_at
    else:
        # 只保存开放题的作答与当时可见快照，未判分的点不能凭空变成 0 分。
        mastery = previous["mastery"] if previous else None
        threshold = previous["threshold"] if previous else None
        due = previous["due_at"] if previous else None
    attempt_id = binding["id"]
    saved = db.execute(
        """INSERT INTO answers
               (attempt_id,answer,result,mastery,threshold,factor,consecutive_success,interval_days,due_at,saved_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            attempt_id,
            answer,
            result,
            mastery,
            threshold,
            plan.factor if plan else None,
            plan.consecutive_success if plan else None,
            plan.interval_days if plan else None,
            due,
            now,
        ),
    )
    if saved.rowcount != 1:
        raise IntegrityError("未能记录作答。")
    if plan:
        schedule.apply(db, binding, plan, now)
        if binding["mistake_id"]:
            access.update_mistake(db, binding, result, now)
    if binding["source"] == "COACH" and not binding["parent_attempt_id"]:
        queued = db.execute("INSERT INTO coach_outbox(attempt_id) VALUES (?)", (attempt_id,))
        if queued.rowcount != 1:
            raise IntegrityError("未能记录待观察作答。")
    return db.execute("SELECT * FROM answers WHERE attempt_id=?", (attempt_id,)).fetchone()


def submit(db: Connection, learner_id: str, attempt_id: str, answer: str, now: int) -> dict:
    if not db.in_transaction:
        raise RuntimeError("作答需要显式事务。")
    binding = owned_attempt(db, learner_id, attempt_id)
    view = access.visibility(db, binding, now)
    if not has_content(answer):
        raise ApiError(422, "EMPTY_ANSWER", "请先填写答案。")
    if len(answer) > 4000 or "\x00" in answer:
        raise ApiError(422, "INVALID_ANSWER", "答案不得超过 4000 个字符。")
    version = load_version(db, binding["card_version"])
    saved = db.execute("SELECT * FROM answers WHERE attempt_id=?", (attempt_id,)).fetchone()
    if saved:
        if saved["answer"] != answer:
            raise ApiError(409, "ATTEMPT_CONFLICT", "本次作答已保存，不能覆盖。如需修改，请另开一轮。")
    else:
        if binding["mistake_id"] and not view.can_submit:
            from learning.mistakes.access import require_open

            require_open(db, binding)
        require_submission(view)
        access.require_point(db, learner_id, binding["scope_id"], binding["point_id"])
        if version["status"] != "ACTIVE":
            raise unavailable()
        saved = _persist(db, binding, answer, grade(version, answer), now)
        # 关闭提示模式时，解析从本轮成功保存后才可见。
        view = access.visibility(db, binding, now)
    return feedback(saved, version, view)


def redeliver(session: Session, attempt_id: str) -> bool:
    """原提交已成功。观察与确认标记同事务，异常仅回滚同步，留给重发或恢复处理。"""
    observe = session.services.observe
    if not observe:
        return False
    try:
        with session.transaction(write=True) as (db, learner_id):
            event = saved_event(db, attempt_id)
            if not event or event["learnerId"] != learner_id:
                return False
            pending = db.execute(
                "SELECT 1 FROM coach_outbox WHERE attempt_id=? AND delivered_at IS NULL", (attempt_id,)
            ).fetchone()
            if not pending:
                return True
            observe(db, event)
            acknowledge(db, attempt_id, session.services.clock())
        return True
    except Exception:  # noqa: BLE001 - 外部观察器故障不能让已提交的判分变成失败。
        return False


def reissue(
    db: Connection, learner_id: str, attempt_id: str, now: int, *, review_round_id: str | None = None
) -> dict:
    reviewing = review_round_id is not None
    binding = owned_attempt(db, learner_id, attempt_id)
    view = access.visibility(db, binding, now)
    if binding["mistake_id"] and not view.can_submit:
        from learning.mistakes.access import require_open

        require_open(db, binding)
    if (
        reviewing
        and binding["assignment_id"] is not None
        and not view.can_submit
        and access.require_scope(db, learner_id, binding["scope_id"]) == "COURSE"
    ):
        access.course_policy().require_review(db, binding, now)
    else:
        require_submission(view)
    version = load_version(db, binding["card_version"], latest=True)
    if version["status"] != "ACTIVE" or (reviewing and version["kind"] == "OPEN"):
        raise unavailable()
    return issue(
        db,
        learner_id=learner_id,
        scope_id=binding["scope_id"],
        point_id=binding["point_id"],
        card={"cardVersion": version["id"]},
        source="REVIEW" if reviewing else binding["source"],
        now=now,
        assignment_id=binding["assignment_id"],
        mistake_id=binding["mistake_id"],
        run_id=binding["run_id"],
        parent_attempt_id=attempt_id,
        review_round_id=review_round_id,
    )


def practice(db: Connection, learner_id: str, round_id: str, now: int) -> dict:
    row = schedule.get_round(db, learner_id, round_id)
    if row["due_at"] > now:
        raise ApiError(409, "REVIEW_NOT_DUE", "该轮尚未到期，请刷新清单。")
    first = owned_attempt(db, learner_id, row["opened_by"])
    # 错题撤销或更正分类后保留个人排期。此时不再派生原错题练习，只找同一点、
    # 本人已判分且当前仍可访问的独立普通题，不去除任一已签发题卡的来源。
    assignment, mistake = first["assignment_id"], first["mistake_id"]
    withdrawn = False
    if mistake:
        from learning.mistakes.access import require_open

        try:
            require_open(db, first)
        except ApiError as exc:
            if exc.code not in ("MISTAKE_DELETED", "POINT_CHANGED"):
                raise
            withdrawn = True
            assignment = mistake = None
    # 其余情况只回退到同一作业与错题来源的已判分卡。
    candidates = db.execute(
        """SELECT a.id FROM attempts a JOIN answers b ON a.id=b.attempt_id
           WHERE a.learner_id=? AND a.scope_id=? AND a.point_id=? AND b.result!='ungraded'
               AND a.assignment_id IS ? AND a.mistake_id IS ?
           ORDER BY b.sequence DESC""",
        (learner_id, row["scope_id"], row["point_id"], assignment, mistake),
    )
    for candidate in candidates:
        try:
            return reissue(db, learner_id, candidate["id"], now, review_round_id=row["id"])
        except ApiError as exc:
            if exc.code != "CARD_UNAVAILABLE" and not (withdrawn and exc.code == "ANSWER_RESTRICTED"):
                raise
    if withdrawn:
        raise ApiError(
            409,
            "CARD_UNAVAILABLE",
            "原错题练习已撤销或更正。请回到该知识点完成一道可判分题，原排期已保留。",
        )
    raise ApiError(409, "CARD_UNAVAILABLE", "本轮暂无可用题卡，原排期未更改，请先回看资料。")
