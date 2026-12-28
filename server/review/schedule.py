"""BR-09。整数计算掌握度、难度系数与间隔，按首次实际到期结清历史轮次。"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from sqlite3 import Connection, IntegrityError, Row

from server.context import ApiError, denied, identifier, timestamp

DAY = 86_400_000
MINUTE = 60_000
BEIJING_OFFSET = 8 * 60 * MINUTE


@dataclass(frozen=True)
class Plan:
    mastery: int
    threshold: float
    factor: int
    consecutive_success: int
    interval_days: int
    due_at: int


def plan(previous: Row | dict | None, result: str, now: int, threshold: float) -> Plan:
    if result not in ("correct", "incorrect"):
        raise ValueError("仅有效判分可以重排。")
    mastery = previous["mastery"] if previous else 0
    factor = previous["factor"] if previous else 250
    if result == "incorrect":
        return Plan(max(0, mastery - 10), threshold, max(130, factor - 32), 0, 0, now + 10 * MINUTE)
    success = previous["consecutive_success"] + 1 if previous else 1
    factor += 10
    if success <= 2:
        days = 1 if success == 1 else 6
    else:
        # x.50 向上取整，无浮点误差，非 Python round 的奇偶舍入。
        days = min(365, (previous["interval_days"] * factor + 50) // 100)
    return Plan(min(100, mastery + 20), threshold, factor, success, days, now + days * DAY)


def _first_due(row: Row, now: int) -> int | None:
    if row["first_due_at"] is not None:
        return row["first_due_at"]
    return row["due_at"] if row["due_at"] <= now else None


def apply(db: Connection, binding: Row, scheduled: Plan, now: int) -> None:
    """先结清最多一轮，再开新轮。调用方本轮答案须已写入当前未提交事务。"""
    key = (binding["learner_id"], binding["scope_id"], binding["point_id"])
    attempt_id = binding["id"]
    old = db.execute(
        """SELECT * FROM review_rounds WHERE learner_id=? AND scope_id=? AND point_id=?
           AND status='SCHEDULED'""",
        key,
    ).fetchone()
    if old:
        due = _first_due(old, now)
        complete = due is not None
        completed = db.execute(
            """UPDATE review_rounds SET status=?,first_due_at=?,completed_by=?,completed_at=?,closed_at=?
               WHERE id=?""",
            (
                "COMPLETED" if complete else "REPLACED",
                due,
                attempt_id if complete else None,
                now if complete else None,
                now,
                old["id"],
            ),
        )
        if completed.rowcount != 1:
            raise IntegrityError("未能结清原排期。")
    progress = db.execute(
        """INSERT INTO progress(learner_id,scope_id,point_id,mastery,threshold,factor,consecutive_success,
                                 interval_days,last_attempt_id,last_saved_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(learner_id,scope_id,point_id) DO UPDATE SET
               mastery=excluded.mastery,threshold=excluded.threshold,factor=excluded.factor,
               consecutive_success=excluded.consecutive_success,interval_days=excluded.interval_days,
               last_attempt_id=excluded.last_attempt_id,last_saved_at=excluded.last_saved_at""",
        (
            *key,
            scheduled.mastery,
            scheduled.threshold,
            scheduled.factor,
            scheduled.consecutive_success,
            scheduled.interval_days,
            attempt_id,
            now,
        ),
    )
    if progress.rowcount != 1:
        raise IntegrityError("未能更新个人进度。")
    scheduled_round = db.execute(
        """INSERT INTO review_rounds
               (id,learner_id,scope_id,point_id,opened_by,opened_at,original_due_at,due_at,status)
           VALUES(?,?,?,?,?,?,?,?,'SCHEDULED')""",
        (identifier(), *key, attempt_id, now, scheduled.due_at, scheduled.due_at),
    )
    if scheduled_round.rowcount != 1:
        raise IntegrityError("未能建立新排期。")


def deactivate(db: Connection, scope_id: str, point_id: str, now: int) -> None:
    # 停用后排期撤销，已到期的分母和进度仍在。课程点可能关联多位学生。
    db.execute(
        """UPDATE review_rounds SET status='CANCELLED',closed_at=?,
               first_due_at=coalesce(first_due_at,CASE WHEN due_at<=? THEN due_at END)
           WHERE scope_id=? AND point_id=? AND status='SCHEDULED'""",
        (now, now, scope_id, point_id),
    )


def counts(db: Connection, learner_id: str, scope_id: str, start: int, end: int, *, now: int) -> dict:
    """统计已验权的 [start,end) 期间。未被下一次操作触及的当前轮，按计划时间判定首次实际到期。"""
    end = min(end, now + 1)  # 包含当前毫秒，排除统计期间内尚未到期的计划。
    row = db.execute(
        """WITH history AS (
             SELECT coalesce(first_due_at,CASE WHEN status='SCHEDULED' THEN due_at END) AS due,completed_at
             FROM review_rounds WHERE learner_id=? AND scope_id=?
           ) SELECT COUNT(*) AS due, COUNT(CASE WHEN completed_at<? THEN 1 END) AS completed
             FROM history WHERE due>=? AND due<?""",
        (learner_id, scope_id, end, start, end),
    ).fetchone()
    return {"completed": row["completed"], "due": row["due"]}


AUTHORIZED_ROUNDS = """
    SELECT r.*,p.name AS point_name,coalesce(path.topic,c.name) AS scope_name,
           s.kind AS scope_kind,progress.mastery
    FROM review_rounds r
    JOIN scopes s ON r.scope_id=s.id
    LEFT JOIN paths path ON path.id=r.scope_id AND path.owner_id=r.learner_id
    LEFT JOIN courses c ON c.id=r.scope_id AND c.active=1
    LEFT JOIN course_members m ON c.id=m.course_id AND m.learner_id=r.learner_id AND m.role='STUDENT'
    JOIN points p ON p.id=r.point_id AND p.scope_id=r.scope_id AND p.active=1
    JOIN progress ON progress.learner_id=r.learner_id AND progress.scope_id=r.scope_id
                     AND progress.point_id=r.point_id
    WHERE r.learner_id=? AND r.status='SCHEDULED'
          AND (path.id IS NOT NULL OR m.learner_id IS NOT NULL)
"""


def item(row: Row, now: int) -> dict:
    return {
        "roundId": row["id"],
        "scopeId": row["scope_id"],
        "scopeName": row["scope_name"],
        "scopeKind": row["scope_kind"],
        "pointId": row["point_id"],
        "pointName": row["point_name"],
        "dueAt": timestamp(row["due_at"]),
        "mastery": row["mastery"] / 100,
        "overdue": (row["due_at"] + BEIJING_OFFSET) // DAY < (now + BEIJING_OFFSET) // DAY,
    }


def due(db: Connection, learner_id: str, now: int) -> list[dict]:
    rows = db.execute(
        AUTHORIZED_ROUNDS + " AND r.due_at<=? ORDER BY r.due_at,r.opened_at,r.rowid", (learner_id, now)
    )
    return [item(r, now) for r in rows]


def get_round(db: Connection, learner_id: str, round_id: str) -> Row:
    row = db.execute(AUTHORIZED_ROUNDS + " AND r.id=?", (learner_id, round_id)).fetchone()
    if not row:
        raise denied()
    return row


def parse_instant(value: str) -> int:
    try:
        target = datetime.fromisoformat(value)
        if target.tzinfo is None:
            raise ValueError
        utc = target.astimezone(UTC)
        ms = (utc - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(milliseconds=1)
        timestamp(ms)  # 入库前确认与反馈、计划列表使用的 UTC 输出兼容。
        return ms
    except (ValueError, OverflowError, OSError):
        raise ApiError(422, "INVALID_DUE_AT", "请填写含时区的有效日期与时间。") from None


def reschedule(db: Connection, learner_id: str, round_id: str, due_at: int, now: int) -> dict:
    row = get_round(db, learner_id, round_id)
    if due_at <= now:
        raise ApiError(422, "INVALID_DUE_AT", "请选择未来的复习时间。")
    if due_at == row["due_at"]:
        return item(row, now)
    logged = db.execute(
        """INSERT INTO review_reschedules(round_id,changed_by,changed_at,old_due_at,new_due_at)
           VALUES (?,?,?,?,?)""",
        (round_id, learner_id, now, row["due_at"], due_at),
    )
    if logged.rowcount != 1:
        raise IntegrityError("未能保存改期记录。")
    changed = db.execute(
        "UPDATE review_rounds SET first_due_at=?,due_at=? WHERE id=?",
        (_first_due(row, now), due_at, round_id),
    )
    if changed.rowcount != 1:
        raise IntegrityError("未能保存改期。")
    return item(get_round(db, learner_id, round_id), now)
