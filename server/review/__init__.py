"""个人进度和当前排期。检索时仍须按当前角色验证范围。"""

from sqlite3 import Connection, Row

from server.context import timestamp


def snapshot(db: Connection, learner_id: str, scope_id: str, point_id: str) -> Row | None:
    return db.execute(
        """SELECT p.*,r.id AS round_id,r.due_at FROM progress p
           LEFT JOIN review_rounds r ON p.learner_id=r.learner_id AND p.scope_id=r.scope_id
               AND p.point_id=r.point_id AND r.status='SCHEDULED'
           WHERE p.learner_id=? AND p.scope_id=? AND p.point_id=?""",
        (learner_id, scope_id, point_id),
    ).fetchone()


def progress(db: Connection, learner_id: str, scope_id: str, point_id: str) -> dict:
    state = snapshot(db, learner_id, scope_id, point_id)
    return display(state)


def display(state: Row | None) -> dict:
    return {
        "mastery": state["mastery"] / 100 if state else None,
        "mastered": bool(state and state["mastery"] / 100 >= state["threshold"]),
        "dueAt": timestamp(state["due_at"]) if state and state["due_at"] is not None else None,
        "roundId": state["round_id"] if state else None,
    }


def for_scope(db: Connection, learner_id: str, scope_id: str) -> dict[str, dict]:
    rows = db.execute(
        """SELECT p.*,r.id AS round_id,r.due_at FROM progress p
           LEFT JOIN review_rounds r ON p.learner_id=r.learner_id AND p.scope_id=r.scope_id
               AND p.point_id=r.point_id AND r.status='SCHEDULED'
           WHERE p.learner_id=? AND p.scope_id=?""",
        (learner_id, scope_id),
    )
    return {row["point_id"]: display(row) for row in rows}
