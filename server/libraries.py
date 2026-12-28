"""资料库的可见范围与维护权限，路径关联不授予新权限。"""

import sqlite3

from fastapi import APIRouter, Response

from .context import ApiError, Current, denied, identifier
from .inputs import LibraryInput

router = APIRouter()


def require_library(
    db: sqlite3.Connection, learner: str, library: str, *, write: bool = False
) -> sqlite3.Row:
    # 私有库读写都要求本人。课程接入时会区分成员读取和教师维护。
    row = db.execute("SELECT * FROM libraries WHERE id=? AND owner_id=?", (library, learner)).fetchone()
    if not row:
        raise denied()
    return row


def set_libraries(db: sqlite3.Connection, learner: str, scope: str, ids: list[str]) -> None:
    if len(set(ids)) != len(ids):
        raise ApiError(422, "DUPLICATE_LIBRARY", "请移除重复的资料库关联。")
    for library in ids:
        require_library(db, learner, library)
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
                    "SELECT id,name FROM libraries WHERE owner_id=? ORDER BY created_at DESC, rowid DESC",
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
