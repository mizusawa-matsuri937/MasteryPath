"""教学关系。所有名单、邀请码与班级操作在同一个事务中核对当前操作者。"""

import secrets
from sqlite3 import Connection

from fastapi import APIRouter, Response
from pydantic import Field

from server.context import ApiError, Current, denied, identifier, timestamp
from server.identity import audit, require_account
from server.identity.auth import Confirmation
from server.identity.passwords import Username
from server.inputs import Input, Name
from server.review.schedule import parse_instant

from . import checked_role, require_course

router = APIRouter(prefix="/courses")


class Expiry(Input):
    inviteExpiresAt: str | None = Field(default=None, max_length=64)


class NewCourse(Expiry):
    name: Name
    term: Name


class Preview(Input):
    code: str = Field(pattern=r"^[0-9]{6}$")


class Join(Preview):
    courseId: str = Field(min_length=1, max_length=128)


class Assistant(Input):
    username: Username
    grant: bool


def _summaries(db: Connection, learner: str, course: str | None = None) -> list[dict]:
    user = require_account(db, learner)
    query = """
        SELECT c.id,c.name,c.term,c.teacher_id,a.display_name AS teacherName,m.role,
               i.code,i.expires_at,
               (SELECT count(*) FROM course_members s
                WHERE s.course_id=c.id AND s.role='STUDENT') AS studentCount
        FROM course_members m JOIN courses c ON m.course_id=c.id
        LEFT JOIN accounts a ON a.learner_id=c.teacher_id
        LEFT JOIN course_invites i ON m.role='TEACHER' AND i.course_id=c.id AND i.revoked_at IS NULL
        WHERE m.learner_id=:learner AND c.active=1
    """
    query += (
        " AND m.course_id=:course" if course is not None else " ORDER BY m.joined_at DESC,m.rowid DESC"
    )
    items = []
    for row in db.execute(query, {"learner": learner, "course": course}):
        role = checked_role(user, row)
        if row["teacherName"] is None:
            raise denied()
        item = {key: row[key] for key in ("id", "name", "term", "teacherName", "studentCount", "role")}
        if role == "TEACHER":
            item.update(
                inviteCode=row["code"],
                inviteExpiresAt=timestamp(row["expires_at"]) if row["expires_at"] else None,
            )
        items.append(item)
    return items


def _details(db: Connection, learner: str, course: str) -> dict:
    items = _summaries(db, learner, course)
    if not items:
        raise denied()
    return items[0]


def _rotate(db: Connection, course: str, raw: str | None, now: int) -> dict:
    expiry = None
    if raw is not None:
        try:
            expiry = parse_instant(raw)
        except ApiError:
            expiry = 0
        if expiry <= now:
            raise ApiError(422, "INVALID_EXPIRY", "邀请码失效时间应为含时区的未来时刻。")
    db.execute(
        "UPDATE course_invites SET revoked_at=? WHERE course_id=? AND revoked_at IS NULL", (now, course)
    )
    # 废弃的码不复用，避免旧二维码指向另一个班。
    for _ in range(64):
        code = f"{secrets.randbelow(1000000):06d}"
        created = db.execute(
            """INSERT INTO course_invites(code,course_id,issued_at,expires_at)
                              VALUES(?,?,?,?) ON CONFLICT(code) DO NOTHING""",
            (code, course, now, expiry),
        )
        if created.rowcount:
            return {"expiresAt": timestamp(expiry) if expiry else None}
    raise ApiError(503, "INVITE_UNAVAILABLE", "暂时无法生成新邀请码，请稍后重试。")


def _change(
    db: Connection,
    course: str,
    learner: str,
    actor: str,
    now: int,
    old: str | None,
    new: str | None,
    joined_at: int | None = None,
) -> None:
    if new is not None:
        db.execute(
            """INSERT INTO course_members(course_id,learner_id,role,joined_at) VALUES(?,?,?,?)
                      ON CONFLICT(course_id,learner_id) DO UPDATE SET role=excluded.role,joined_at=excluded.joined_at""",
            (course, learner, new, now if joined_at is None else joined_at),
        )
    else:
        db.execute("DELETE FROM course_members WHERE course_id=? AND learner_id=?", (course, learner))
    db.execute(
        """INSERT INTO membership_history(course_id,learner_id,old_role,new_role,changed_by,changed_at)
                  VALUES(?,?,?,?,?,?)""",
        (course, learner, old, new, actor, now),
    )


def _preview(db: Connection, learner: str, code: str, now: int) -> dict:
    require_account(db, learner)
    row = db.execute(
        """SELECT c.id,c.name,c.term,a.display_name AS teacherName FROM course_invites i
           JOIN courses c ON i.course_id=c.id JOIN accounts a ON a.learner_id=c.teacher_id
           WHERE i.code=? AND c.active=1 AND i.revoked_at IS NULL AND (i.expires_at IS NULL OR i.expires_at>?)""",
        (code, now),
    ).fetchone()
    if not row:
        raise ApiError(409, "INVALID_INVITE", "邀请码无效、已重置或已过期，请向任课教师确认。")
    joined = db.execute(
        "SELECT 1 FROM course_members WHERE course_id=? AND learner_id=?", (row["id"], learner)
    ).fetchone()
    return dict(row) | {"joined": bool(joined)}


def _members(db: Connection, course: str) -> dict:
    rows = db.execute(
        """SELECT a.id AS accountId,a.username,a.display_name AS displayName,m.role,m.joined_at
           FROM course_members m JOIN accounts a ON m.learner_id=a.learner_id WHERE m.course_id=?
           ORDER BY CASE m.role WHEN 'TEACHER' THEN 0 WHEN 'ASSISTANT' THEN 1 ELSE 2 END,m.joined_at,m.rowid""",
        (course,),
    ).fetchall()
    return {
        "items": [
            {
                "accountId": r["accountId"],
                "username": r["username"],
                "displayName": r["displayName"],
                "role": r["role"],
                "joinedAt": timestamp(r["joined_at"]),
            }
            for r in rows
        ]
    }


@router.get("")
def list_courses(session: Current):
    with session.transaction() as (db, learner):
        return {"items": _summaries(db, learner)}


@router.post("", status_code=201)
def create_course(data: NewCourse, session: Current):
    with session.transaction(write=True) as (db, learner):
        if require_account(db, learner)["qualification"] != "APPROVED":
            raise ApiError(403, "QUALIFICATION_REQUIRED", "教师资格通过后才能建班。")
        now = session.services.clock()
        course = identifier()
        db.execute("INSERT INTO scopes(id,kind) VALUES(?,'COURSE')", (course,))
        db.execute(
            "INSERT INTO courses(id,name,term,teacher_id,created_at) VALUES(?,?,?,?,?)",
            (course, data.name, data.term, learner, now),
        )
        _change(db, course, learner, learner, now, None, "TEACHER")
        _rotate(db, course, data.inviteExpiresAt, now)
        audit(
            db,
            learner,
            "COURSE_CREATED",
            course,
            now,
            reason="建立教学班",
            after={"name": data.name, "term": data.term},
        )
        return _details(db, learner, course)


@router.post("/preview")
def preview(data: Preview, session: Current):
    with session.transaction() as (db, learner):
        return _preview(db, learner, data.code, session.services.clock())


@router.post("/join")
def join(data: Join, session: Current):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        course = _preview(db, learner, data.code, now)
        if course["id"] != data.courseId:
            raise ApiError(409, "INVITE_CHANGED", "预览班级与邀请码不符，请重新核对。")
        if not course["joined"]:
            _change(db, data.courseId, learner, learner, now, None, "STUDENT")
            audit(
                db,
                learner,
                "COURSE_JOINED",
                data.courseId,
                now,
                reason="确认加入教学班",
                after={"role": "STUDENT"},
            )
        return _details(db, learner, data.courseId)


@router.get("/{course}")
def details(course: str, session: Current):
    with session.transaction() as (db, learner):
        return _details(db, learner, course)


@router.post("/{course}/leave", status_code=204)
def leave(course: str, data: Confirmation, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course, roles=("STUDENT",))
        if not data.confirm:
            raise ApiError(422, "CONFIRM_REQUIRED", "请先确认退出本教学班。")
        now = session.services.clock()
        _change(db, course, learner, learner, now, "STUDENT", None)
        if session.services.revoke:
            session.services.revoke(db, learner, now, course)
        audit(
            db, learner, "COURSE_LEFT", course, now, reason="确认退出教学班", before={"role": "STUDENT"}
        )
    return Response(status_code=204)


@router.post("/{course}/invite")
def reset_invite(course: str, session: Current, data: Expiry | None = None):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course, roles=("TEACHER",))
        now = session.services.clock()
        prior = _details(db, learner, course)
        updated = _rotate(db, course, data.inviteExpiresAt if data else None, now)
        audit(
            db,
            learner,
            "INVITE_RESET",
            course,
            now,
            reason="重置班级邀请码",
            before={"expiresAt": prior["inviteExpiresAt"]},
            after=updated,
        )
        return _details(db, learner, course)


@router.get("/{course}/members")
def members(course: str, session: Current):
    with session.transaction() as (db, learner):
        require_course(db, learner, course, roles=("TEACHER",))
        return _members(db, course)


@router.post("/{course}/assistants")
def assistants(course: str, data: Assistant, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course, roles=("TEACHER",))
        row = db.execute(
            """SELECT a.id,a.learner_id,a.disabled,m.role,m.joined_at,g.prior_student_at
                          FROM accounts a LEFT JOIN course_members m ON m.learner_id=a.learner_id AND m.course_id=?
                          LEFT JOIN assistant_grants g ON g.learner_id=a.learner_id AND g.course_id=?
                          WHERE a.username=?""",
            (course, course, data.username),
        ).fetchone()
        if not row or row["role"] == "TEACHER" or (data.grant and row["disabled"]):
            raise ApiError(422, "INVALID_ASSISTANT", "请确认目标账号存在、可用且不是本班任课教师。")
        target, old = row["learner_id"], row["role"]
        if data.grant == (old == "ASSISTANT"):
            return _members(db, course)
        now = session.services.clock()
        if data.grant:
            role = "ASSISTANT"
            if old == "STUDENT" and session.services.revoke:
                session.services.revoke(db, target, now, course)
            _change(db, course, target, learner, now, old, role)
            db.execute(
                """INSERT INTO assistant_grants(course_id,learner_id,prior_student_at,granted_at)
                          VALUES(?,?,?,?)""",
                (course, target, row["joined_at"], now),
            )
        else:
            role = "STUDENT" if row["prior_student_at"] is not None else None
            _change(db, course, target, learner, now, old, role, row["prior_student_at"])
            db.execute(
                "DELETE FROM assistant_grants WHERE course_id=? AND learner_id=?", (course, target)
            )
        audit(
            db,
            learner,
            "ASSISTANT_CHANGED",
            row["id"],
            now,
            reason="授予本班助教" if data.grant else "撤销本班助教",
            before={"courseId": course, "role": old},
            after={"courseId": course, "role": role},
        )
        return _members(db, course)
