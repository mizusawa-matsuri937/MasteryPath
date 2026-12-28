"""资料库的可见范围与维护权限，路径关联不授予新权限。"""

import sqlite3

from fastapi import APIRouter, Response

from .context import ApiError, Current, denied, identifier
from .courses import require_course
from .inputs import LibraryInput

router = APIRouter()


def course_for_library(db: sqlite3.Connection, library: str) -> str | None:
    if not db.execute("SELECT 1 FROM scopes WHERE kind='COURSE' LIMIT 1").fetchone():
        return None
    linked = db.execute(
        """SELECT cl.course_id,sl.scope_id FROM course_libraries cl
                           LEFT JOIN scope_libraries sl ON cl.course_id=sl.scope_id AND cl.library_id=sl.library_id
                           WHERE cl.library_id=?""",
        (library,),
    ).fetchone()
    if linked:
        if not linked["scope_id"]:
            raise denied()
        return linked["course_id"]
    if db.execute(
        """SELECT 1 FROM scope_libraries sl JOIN scopes s ON sl.scope_id=s.id
                     WHERE sl.library_id=? AND s.kind='COURSE'""",
        (library,),
    ).fetchone():
        raise denied()
    return None


def require_library(
    db: sqlite3.Connection, learner: str, library: str, *, write: bool = False
) -> sqlite3.Row:
    row = db.execute("SELECT * FROM libraries WHERE id=?", (library,)).fetchone()
    if not row:
        raise denied()
    course = course_for_library(db, library)
    if course:
        require_course(db, learner, course, roles=("TEACHER",) if write else None)
    elif row["owner_id"] != learner:
        raise denied()
    return row


def set_libraries(db: sqlite3.Connection, learner: str, scope: str, ids: list[str]) -> None:
    if len(set(ids)) != len(ids):
        raise ApiError(422, "DUPLICATE_LIBRARY", "请移除重复的资料库关联。")
    for library in ids:
        require_library(db, learner, library)
        if course_for_library(db, library):
            raise denied()
    db.execute("DELETE FROM scope_libraries WHERE scope_id=?", (scope,))
    db.executemany(
        "INSERT INTO scope_libraries(scope_id,library_id,ordinal) VALUES (?,?,?)",
        ((scope, library, ordinal) for ordinal, library in enumerate(ids, 1)),
    )


@router.get("/libraries")
def libraries(session: Current):
    with session.transaction() as (db, learner):
        return {
            "items": [
                dict(row)
                for row in db.execute(
                    """SELECT id,name FROM libraries WHERE owner_id=?
                       AND NOT EXISTS (SELECT 1 FROM course_libraries cl WHERE cl.library_id=libraries.id)
                       ORDER BY created_at DESC, rowid DESC""",
                    (learner,),
                )
            ]
        }


@router.post("/libraries", status_code=201)
def create_library(data: LibraryInput, session: Current):
    library = identifier()
    with session.transaction(write=True) as (db, learner):
        db.execute(
            "INSERT INTO libraries(id,owner_id,name,created_at) VALUES (?,?,?,?)",
            (library, learner, data.name, session.services.clock()),
        )
    return {"id": library, "name": data.name}


@router.delete("/libraries/{library}", status_code=204)
def delete_library(library: str, session: Current):
    try:
        with session.transaction(write=True) as (db, learner):
            require_library(db, learner, library, write=True)
            course = course_for_library(db, library)
            if course:
                db.execute(
                    "DELETE FROM scope_libraries WHERE scope_id=? AND library_id=?", (course, library)
                )
            # 路径、课程和引用均以外键保护。CASCADE 只释放未被引用的原件、版本与索引。
            db.execute("DELETE FROM libraries WHERE id=?", (library,))
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode in (
            sqlite3.SQLITE_CONSTRAINT_TRIGGER,
            sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY,
        ):
            raise ApiError(409, "LIBRARY_IN_USE", "资料库仍有关联。") from exc
        raise
    return Response(status_code=204)


@router.get("/libraries/{library}")
def info(library: str, session: Current):
    with session.transaction() as (db, learner):
        row = require_library(db, learner, library)
        course = course_for_library(db, library)
        return {
            "id": library,
            "name": row["name"],
            "courseId": course,
            "canManage": not course or require_course(db, learner, course) == "TEACHER",
        }


@router.get("/courses/{course}/libraries")
def course_libraries(course: str, session: Current):
    with session.transaction() as (db, learner):
        teacher = require_course(db, learner, course) == "TEACHER"
        rows = db.execute(
            """SELECT l.id,l.name FROM course_libraries c JOIN libraries l ON l.id=c.library_id
                           JOIN scope_libraries sl ON sl.scope_id=c.course_id AND sl.library_id=l.id
                           WHERE c.course_id=? ORDER BY sl.ordinal""",
            (course,),
        )
        return {"items": [dict(r) | {"courseId": course, "canManage": teacher} for r in rows]}


@router.post("/courses/{course}/libraries", status_code=201)
def create_course_library(course: str, data: LibraryInput, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course, roles=("TEACHER",))
        library = identifier()
        db.execute(
            "INSERT INTO libraries(id,owner_id,name,created_at) VALUES(?,?,?,?)",
            (library, learner, data.name, session.services.clock()),
        )
        db.execute("INSERT INTO course_libraries(course_id,library_id) VALUES(?,?)", (course, library))
        db.execute(
            """INSERT INTO scope_libraries(scope_id,library_id,ordinal)
                      SELECT ?,?,coalesce(max(ordinal),0)+1 FROM scope_libraries WHERE scope_id=?""",
            (course, library, course),
        )
        return {"id": library, "name": data.name, "courseId": course, "canManage": True}
