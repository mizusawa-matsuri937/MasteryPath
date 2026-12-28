"""读取已签发题卡及不可变作答快照，按当前权限决定展示的字段。"""

from sqlite3 import Connection, Row

from server.context import denied, system_time, timestamp

from . import access
from .cards import load_version, public_card


def owned_attempt(db: Connection, learner_id: str, attempt_id: str) -> Row:
    row = db.execute(
        "SELECT * FROM attempts WHERE id=? AND learner_id=?", (attempt_id, learner_id)
    ).fetchone()
    if not row:
        raise denied()
    access.require_point(db, learner_id, row["scope_id"], row["point_id"], active=False)
    return row


def feedback(answer: Row, version: Row, view: access.Visibility) -> dict:
    mastery = answer["mastery"] / 100 if answer["mastery"] is not None else None
    data = {
        "attemptId": answer["attempt_id"],
        "result": answer["result"],
        "answer": answer["answer"],
        "mastery": mastery,
        "mastered": mastery is not None and mastery >= answer["threshold"],
        "dueAt": timestamp(answer["due_at"]) if answer["due_at"] is not None else None,
        "savedAt": timestamp(answer["saved_at"]),
    }
    direction = view.safe_direction if view.safe_direction is not None else version["direction"]
    if direction:
        data["direction"] = direction
    if view.can_explain:
        if version["correct_answer"]:
            data["correctAnswer"] = version["correct_answer"]
        if version["explanation"]:
            data["explanation"] = version["explanation"]
    return data


def get_attempt(db: Connection, learner_id: str, attempt_id: str, now: int) -> dict:
    binding = owned_attempt(db, learner_id, attempt_id)
    view = access.visibility(db, binding, now)
    version = load_version(db, binding["card_version"])
    answer = db.execute("SELECT * FROM answers WHERE attempt_id=?", (attempt_id,)).fetchone()
    return {
        "card": public_card(binding, version),
        "feedback": feedback(answer, version, view) if answer else None,
    }


def get_card(db: Connection, learner_id: str, attempt_id: str, now: int | None = None) -> dict:
    return get_attempt(db, learner_id, attempt_id, system_time() if now is None else now)["card"]


def saved_event(db: Connection, attempt_id: str) -> dict | None:
    """仅向同进程教练交接已提交的首次出题结果，主动重练不推进旧运行。"""
    row = db.execute(
        """SELECT a.*,b.result,b.mastery,b.due_at,b.saved_at FROM attempts a
           JOIN answers b ON b.attempt_id=a.id WHERE a.id=? AND a.source='COACH'
           AND a.parent_attempt_id IS NULL""",
        (attempt_id,),
    ).fetchone()
    if not row:
        return None
    return {
        "learnerId": row["learner_id"],
        "scopeId": row["scope_id"],
        "pointId": row["point_id"],
        "attemptId": attempt_id,
        "cardVersion": row["card_version"],
        "runId": row["run_id"],
        "result": row["result"],
        "mastery": row["mastery"] / 100 if row["mastery"] is not None else None,
        "dueAt": timestamp(row["due_at"]) if row["due_at"] is not None else None,
        "savedAt": timestamp(row["saved_at"]),
    }


def acknowledge(db: Connection, attempt_id: str, now: int) -> None:
    """主动补读或投递观察均在事务中幂等确认，不改变首次观察的时间。"""
    db.execute(
        "UPDATE coach_outbox SET delivered_at=? WHERE attempt_id=? AND delivered_at IS NULL",
        (now, attempt_id),
    )
