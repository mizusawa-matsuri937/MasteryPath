"""依据原问题和题卡签发记录恢复课程来源。客户端不指定作业、题版和作答人。"""

from dataclasses import dataclass
from sqlite3 import Connection, IntegrityError, Row

from learning.course import policy
from server.assessment import access, get_attempt
from server.context import ApiError, denied
from server.courses import require_course


def student(db: Connection, learner: str, scope: str) -> None:
    require_course(db, learner, scope, roles=("STUDENT",))


def deleted() -> ApiError:
    return ApiError(409, "MISTAKE_DELETED", "错题已删除，请返回错题本查看其他记录。")


def require_mistake(db: Connection, learner_id: str, mistake_id: str, *, active: bool = True) -> Row:
    row = db.execute(
        "SELECT * FROM mistakes WHERE id=? AND learner_id=?", (mistake_id, learner_id)
    ).fetchone()
    if not row:
        raise denied()
    student(db, learner_id, row["scope_id"])
    if active and row["deleted_at"] is not None:
        raise deleted()
    access.require_point(db, learner_id, row["scope_id"], row["point_id"], active=active)
    return row


@dataclass(frozen=True)
class Origin:
    point: str | None
    question: str | None = None
    attempt: str | None = None
    assignment: str | None = None
    assignment_point: str | None = None
    assignment_attempt: str | None = None
    stem: str = ""
    answer: str = ""

    def source(self, image: str | None) -> str:
        if self.question:
            return "QUESTION"
        if self.attempt:
            return "ATTEMPT"
        return "PHOTO" if image else "MANUAL"


def origin(
    db: Connection, learner: str, scope: str, question_id: str | None, attempt_id: str | None, now: int
) -> Origin:
    student(db, learner, scope)
    point = assignment = None
    stem = answer = ""
    if question_id is not None:
        question = db.execute(
            """SELECT * FROM tutor_questions WHERE id=? AND learner_id=? AND scope_id=?""",
            (question_id, learner, scope),
        ).fetchone()
        if not question or (attempt_id and question["context_attempt_id"] != attempt_id):
            raise denied()
        point, stem = question["point_id"], question["question"]
        assignment, attempt_id = question["assignment_id"], question["context_attempt_id"]
        policy.authorize(db, learner, scope, point, assignment, attempt_id, now, active=False)
    if attempt_id is not None:
        saved = get_attempt(db, learner, attempt_id, now)
        card, feedback = saved["card"], saved["feedback"]
        if card["scopeId"] != scope or (point and point != card["pointId"]):
            raise denied()
        if question_id is None:
            if feedback is None:
                raise ApiError(409, "ANSWER_REQUIRED", "请先保存本轮作答，再加入错题本。")
            stem = card["stem"]
        point, answer = card["pointId"], feedback["answer"] if feedback else ""
        assignment = card.get("assignmentId")
        if card.get("mistakeId"):
            parent = require_mistake(db, learner, card["mistakeId"])
            return Origin(
                point,
                question_id,
                attempt_id,
                assignment,
                parent["assignment_point_id"],
                parent["assignment_attempt_id"],
                stem,
                answer,
            )
    return Origin(
        point,
        question_id,
        attempt_id,
        assignment,
        point if assignment else None,
        attempt_id if assignment else None,
        stem,
        answer,
    )


def protected(
    db: Connection, learner: str, scope: str, source: Origin, point: str | None, text: str, now: int
) -> bool:
    if source.assignment:
        # 同类题可以改分类点或题版。作业答案权限始终回到最初绑定。
        if not source.assignment_point:
            raise denied()
        origin_point = access.require_point(db, learner, scope, source.assignment_point, active=False)
        if policy.authorize(
            db,
            learner,
            scope,
            source.assignment_point,
            source.assignment,
            source.assignment_attempt,
            now,
            active=bool(origin_point["active"]),
        )["restricted"]:
            return True
    for candidate in {point, source.point} - {None, source.assignment_point}:
        if policy.authorize(db, learner, scope, candidate, None, None, now, active=False)["restricted"]:
            return True
    return policy.protected_text(
        db,
        learner,
        scope,
        text,
        now,
        assignment_id=source.assignment,
        attempt_id=source.assignment_attempt,
    )


def restricted(db: Connection, row: Row, now: int) -> bool:
    return protected(
        db,
        row["learner_id"],
        row["scope_id"],
        Origin(
            row["source_point_id"],
            row["question_id"],
            row["attempt_id"],
            row["assignment_id"],
            row["assignment_point_id"],
            row["assignment_attempt_id"],
        ),
        row["point_id"],
        row["stem"] + "\n" + row["answer"],
        now,
    )


def first_round(db: Connection, mistake_id: str, now: int) -> None:
    opened = db.execute(
        """INSERT INTO mistake_rounds(mistake_id,ordinal,round,understood_count,opened_at,status)
           VALUES(?,1,1,0,?,'ACTIVE')""",
        (mistake_id, now),
    )
    if opened.rowcount != 1:
        raise IntegrityError("未能建立首轮练习。")


def record_revision(db: Connection, mistake_id: str) -> None:
    saved = db.execute(
        """INSERT INTO mistake_revisions(mistake_id,revision,scope_id,point_id,stem,answer,cause,changed_at)
           SELECT id,revision,scope_id,point_id,stem,answer,cause,updated_at FROM mistakes WHERE id=?""",
        (mistake_id,),
    )
    if saved.rowcount != 1:
        raise IntegrityError("未能记录错题修订。")


def advance(db: Connection, binding: Row, result: str, now: int) -> None:
    """由 UC-04 的同一写事务调用。每个成功判分的关联作答至多结转一次。"""
    if not db.in_transaction:
        raise RuntimeError("错题轮次必须在作答事务内结转。")
    if result not in ("correct", "incorrect"):
        raise denied()
    mistake = require_mistake(db, binding["learner_id"], binding["mistake_id"])
    if (
        binding["source"] not in ("SIMILAR", "REVIEW")
        or binding["scope_id"] != mistake["scope_id"]
        or binding["point_id"] != mistake["point_id"]
        or binding["assignment_id"] != mistake["assignment_id"]
    ):
        raise denied()
    previous = db.execute(
        """UPDATE mistake_rounds SET status='COMPLETED',closed_at=?
           WHERE mistake_id=? AND status='ACTIVE' RETURNING *""",
        (now, mistake["id"]),
    ).fetchone()
    if not previous:
        raise IntegrityError("未能结清当前练习轮次。")
    right = result == "correct"
    opened = db.execute(
        """INSERT INTO mistake_rounds(mistake_id,ordinal,round,understood_count,opened_at,opened_by,status)
           VALUES(?,?,?,?,?,?,'ACTIVE')""",
        (
            mistake["id"],
            previous["ordinal"] + 1,
            previous["round"] + 1 if right else 1,
            previous["understood_count"] + int(right),
            now,
            binding["id"],
        ),
    )
    if opened.rowcount != 1:
        raise IntegrityError("未能保存下一轮练习。")
