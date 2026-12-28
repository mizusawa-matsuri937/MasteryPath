"""UC-05 的本地状态机。观察只读取已提交的结果，决不写进度或排期。"""

from __future__ import annotations

from datetime import datetime
from sqlite3 import Connection, Row

from server.context import denied, identifier

ACTIVE = ("RUNNING", "WAITING_ANSWER")


def read(db: Connection, learner: str, run_id: str) -> Row:
    row = db.execute(
        "SELECT * FROM coach_runs WHERE id=? AND learner_id=?", (run_id, learner)
    ).fetchone()
    if not row:
        raise denied()
    return row


def create(
    db: Connection,
    learner: str,
    scope: str,
    point: str,
    now: int,
    mastery: float | None,
    assignment_id: str | None,
    attempt_id: str | None,
    *,
    target: float = 0.8,
    max_steps: int = 12,
) -> Row:
    run_id = identifier()
    db.execute(
        """INSERT INTO coach_runs(id,learner_id,scope_id,point_id,created_at,status,mastery,
                                  assignment_id,context_attempt_id,target,max_steps)
           VALUES (?,?,?,?,?,'RUNNING',?,?,?,?,?)""",
        (run_id, learner, scope, point, now, mastery, assignment_id, attempt_id, target, max_steps),
    )
    return read(db, learner, run_id)


def steps(db: Connection, run: Row) -> list[Row]:
    return db.execute(
        "SELECT * FROM coach_steps WHERE run_id=? ORDER BY number", (run["id"],)
    ).fetchall()


def finish(db: Connection, run: Row, status: str, reason: str, now: int) -> Row:
    db.execute(
        """UPDATE coach_runs SET status=?,reason=?,ended_at=?,ticket=NULL,expires_at=NULL
           WHERE id=? AND status IN ('RUNNING','WAITING_ANSWER')""",
        (status, reason, now, run["id"]),
    )
    return read(db, run["learner_id"], run["id"])


def check_end(
    db: Connection, run: Row, now: int, *, model_end: bool = False, graded: bool = False
) -> Row:
    """末步出题仍在等答。只有观察到保存结果后才按优先级判定。"""
    if run["status"] != "RUNNING":
        return run
    if run["consecutive_wrong"] >= 3:
        return finish(db, run, "STOPPED", "THREE_WRONG", now)
    # 下调阈值不会追溯判定旧成绩。恢复、即时动作或开放题都不是一次新的有效判分。
    if graded and run["mastery"] is not None and run["mastery"] >= run["target"]:
        return finish(db, run, "COMPLETED", "MASTERED", now)
    if run["step_count"] >= run["max_steps"]:
        return finish(db, run, "COMPLETED", "STEP_LIMIT", now)
    if model_end:
        return finish(db, run, "COMPLETED", "MODEL_END", now)
    return run


def append(
    db: Connection,
    run: Row,
    now: int,
    action: str,
    text: str,
    *,
    card: dict | None = None,
    review_id: str | None = None,
    chunk_id: str | None = None,
) -> Row:
    """由调用方将签发与本步放在同一写事务，失败时均不留存。"""
    if run["status"] != "RUNNING" or run["step_count"] >= run["max_steps"]:
        raise ValueError("当前运行不能继续引导。")
    step = run["step_count"] + 1
    db.execute(
        """INSERT INTO coach_steps(run_id,number,action,text,created_at,attempt_id,
                                   card_version,review_id,chunk_id) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            run["id"],
            step,
            action,
            text,
            now,
            card["attemptId"] if card else None,
            card["cardVersion"] if card else None,
            review_id,
            chunk_id,
        ),
    )
    db.execute(
        "UPDATE coach_runs SET step_count=?,status=?,ticket=NULL,expires_at=NULL WHERE id=?",
        (step, "WAITING_ANSWER" if card else "RUNNING", run["id"]),
    )
    updated = read(db, run["learner_id"], run["id"])
    return check_end(db, updated, now, model_end=action == "END")


def _saved(db: Connection, attempt_id: str) -> dict | None:
    from learning.tutor.shared import assessment

    return assessment().saved_event(db, attempt_id)


def observe(db: Connection, event: dict) -> bool:
    """事件只作定位。伪造、乱序或未提交的结果均不能推进运行。"""
    if not event.get("runId") or not event.get("attemptId"):
        return False
    waiting = db.execute(
        """SELECT r.* FROM coach_runs r JOIN coach_steps s ON s.run_id=r.id AND s.number=r.step_count
           WHERE r.status='WAITING_ANSWER' AND r.id=? AND r.learner_id=? AND r.scope_id=?
             AND r.point_id=? AND s.attempt_id=? AND s.card_version=? AND s.observed_at IS NULL""",
        tuple(
            event.get(k)
            for k in ("runId", "learnerId", "scopeId", "pointId", "attemptId", "cardVersion")
        ),
    ).fetchone()
    if not waiting:
        return False
    saved = _saved(db, event["attemptId"])
    keys = ("learnerId", "scopeId", "pointId", "runId", "attemptId", "cardVersion", "result", "mastery")
    if not saved or any(saved[k] != event.get(k) for k in keys):
        return False
    now = round(datetime.fromisoformat(saved["savedAt"]).timestamp() * 1000)
    wrong = waiting["consecutive_wrong"]
    if saved["result"] == "correct":
        wrong = 0
    elif saved["result"] == "incorrect":
        wrong += 1
    db.execute(
        "UPDATE coach_steps SET result=?,observed_at=? WHERE run_id=? AND number=?",
        (saved["result"], now, waiting["id"], waiting["step_count"]),
    )
    db.execute(
        """UPDATE coach_runs SET status='RUNNING',consecutive_wrong=?,mastery=coalesce(?,mastery)
           WHERE id=?""",
        (wrong, saved["mastery"], waiting["id"]),
    )
    check_end(
        db,
        read(db, waiting["learner_id"], waiting["id"]),
        now,
        graded=saved["result"] in ("correct", "incorrect"),
    )
    return True


def reconcile(db: Connection, run: Row, now: int | None = None) -> Row:
    """服务重启、丢失回调或会话写入暂时失败时，在原等待步骤上补同步。"""
    if run["status"] == "WAITING_ANSWER":
        pending = db.execute(
            "SELECT attempt_id FROM coach_steps WHERE run_id=? AND number=?",
            (run["id"], run["step_count"]),
        ).fetchone()
        event = _saved(db, pending["attempt_id"])
        if event and observe(db, event):
            if now is not None:
                from learning.tutor.shared import assessment

                assessment().acknowledge(db, pending["attempt_id"], now)
            return read(db, run["learner_id"], run["id"])
    return run


def deactivate(db: Connection, scope_id: str, point_id: str, now: int) -> None:
    active = db.execute(
        """SELECT * FROM coach_runs WHERE scope_id=? AND point_id=?
           AND status IN ('RUNNING','WAITING_ANSWER')""",
        (scope_id, point_id),
    ).fetchall()
    for run in active:
        finish(db, reconcile(db, run, now), "FAILED", "POINT_INACTIVE", now)


def revoke(db: Connection, learner_id: str, now: int, scope_id: str | None = None) -> None:
    """禁用账号或失去本班学生身份时，同事务结束相关运行并使在途决策过期。"""
    active = db.execute(
        """SELECT * FROM coach_runs WHERE learner_id=? AND (? IS NULL OR scope_id=?)
           AND status IN ('RUNNING','WAITING_ANSWER')""",
        (learner_id, scope_id, scope_id),
    ).fetchall()
    for run in active:
        finish(db, reconcile(db, run, now), "FAILED", "ACCESS_DENIED", now)


def invalidate_card(db: Connection, card_version: str, now: int) -> None:
    waiting = db.execute(
        """SELECT r.* FROM coach_runs r JOIN coach_steps s ON s.run_id=r.id AND s.number=r.step_count
           WHERE r.status='WAITING_ANSWER' AND s.card_version=? AND s.result IS NULL""",
        (card_version,),
    ).fetchall()
    for run in waiting:
        updated = reconcile(db, run, now)
        if updated["status"] == "WAITING_ANSWER":
            finish(db, updated, "FAILED", "INVALID_CARD", now)
