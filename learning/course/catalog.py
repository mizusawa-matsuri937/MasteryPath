"""共享课程目录。目录修订按班级串行，掌握度和排期只从当前学习者读取。"""

from sqlite3 import Connection

from fastapi import APIRouter
from pydantic import Field, ValidationError

from server.context import ApiError, Current, DeactivateHook, denied, identifier
from server.courses import require_course
from server.identity import audit
from server.inputs import Input, ModuleInput, Name, ObjectId
from server.review import display, for_scope
from server.workspace import save_map

from .catalog_outline import Outline, add_outline, course_outline

router = APIRouter(prefix="/courses/{course_id}/catalog")
EDITORS = ("TEACHER", "ASSISTANT")


class Chapter(Input):
    id: ObjectId | None = None
    title: Name
    sections: list[ModuleInput] = Field(default_factory=list, max_length=1000)


class Catalog(Input):
    revision: int = Field(ge=0, le=2**63 - 2)
    chapters: list[Chapter] = Field(max_length=200)


def revision(db: Connection, course_id: str) -> int:
    row = db.execute("SELECT revision FROM course_catalogs WHERE course_id=?", (course_id,)).fetchone()
    return row[0] if row else 0


def _view(db: Connection, course: str, learner: str) -> dict:
    chapters = {
        row["id"]: {"id": row["id"], "title": row["title"], "sections": []}
        for row in db.execute(
            "SELECT id,title FROM course_chapters WHERE course_id=? ORDER BY ordinal", (course,)
        )
    }
    sections = {}
    for row in db.execute(
        """SELECT m.id,m.title,s.chapter_id FROM modules m
           JOIN course_sections s ON s.course_id=m.scope_id AND s.module_id=m.id
           WHERE m.scope_id=? ORDER BY m.ordinal""",
        (course,),
    ):
        section = {"id": row["id"], "title": row["title"], "points": []}
        sections[row["id"]] = section
        chapters[row["chapter_id"]]["sections"].append(section)
    progress = for_scope(db, learner, course)
    for row in db.execute("SELECT * FROM points WHERE scope_id=? ORDER BY ordinal", (course,)):
        sections[row["module_id"]]["points"].append(
            {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"],
                "active": bool(row["active"]),
                **progress.get(row["id"], display(None)),
            }
        )
    return {"revision": revision(db, course), "chapters": list(chapters.values())}


def _sections(data: Catalog) -> list[ModuleInput]:
    modules = [section for chapter in data.chapters for section in chapter.sections]
    if len(modules) > 1000 or sum(len(section.points) for section in modules) > 5000:
        raise ApiError(422, "CATALOG_TOO_LARGE", "每门课最多保存 1000 节、5000 个知识点。")
    return modules


def _save(
    db: Connection,
    course: str,
    learner: str,
    data: Catalog,
    now: int,
    on_deactivate: DeactivateHook | None,
) -> None:
    if revision(db, course) != data.revision:
        raise ApiError(409, "REVISION_CONFLICT", "目录已有更新，请重新读取后再保存。")
    old = {row[0] for row in db.execute("SELECT id FROM course_chapters WHERE course_id=?", (course,))}
    existing = [chapter.id for chapter in data.chapters if chapter.id is not None]
    if set(existing) - old:
        raise denied()
    if len(existing) != len(set(existing)):
        raise ApiError(422, "DUPLICATE_NODE", "课程目录中存在重复的章标识。")

    def deactivate(conn: Connection, scope: str, point: str, instant: int) -> None:
        from .assignments import point_in_use

        if point_in_use(conn, scope, point, instant):
            raise ApiError(409, "POINT_IN_USE", "未截止的作业仍在使用此知识点，暂时无法停用。")
        if on_deactivate is None:
            raise ApiError(503, "SERVICE_UNAVAILABLE", "暂时无法撤销排期，请稍后重试。")
        on_deactivate(conn, scope, point, instant)

    # 由同一地图服务检查点归属、遗漏、重复和只读进度，并为新增节和点分配标识。
    save_map(db, course, learner, _sections(data), now, deactivate)
    db.execute(
        """INSERT INTO course_catalogs(course_id,revision) VALUES (?,1)
           ON CONFLICT(course_id) DO UPDATE SET revision=revision+1""",
        (course,),
    )
    # 只重排章及所属关系，模块和点的外键不变。
    db.execute("DELETE FROM course_chapters WHERE course_id=?", (course,))
    owners = []
    for position, chapter in enumerate(data.chapters, 1):
        chapter_id = chapter.id or identifier()
        db.execute(
            "INSERT INTO course_chapters(id,course_id,title,ordinal) VALUES (?,?,?,?)",
            (chapter_id, course, chapter.title, position),
        )
        owners.extend([chapter_id] * len(chapter.sections))
    modules = db.execute("SELECT id FROM modules WHERE scope_id=? ORDER BY ordinal", (course,))
    db.executemany(
        "INSERT INTO course_sections(course_id,chapter_id,module_id) VALUES (?,?,?)",
        ((course, owner, row[0]) for owner, row in zip(owners, modules, strict=True)),
    )
    audit(
        db,
        learner,
        "CATALOG_SAVE",
        course,
        now,
        reason="保存课程目录",
        before={"revision": data.revision},
        after={"revision": data.revision + 1},
    )


@router.get("")
def read_catalog(course_id: str, session: Current):
    with session.transaction() as (db, learner):
        require_course(db, learner, course_id)
        return _view(db, course_id, learner)


@router.put("")
def save_catalog(course_id: str, data: Catalog, session: Current):
    with session.transaction(write=True) as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        _save(db, course_id, learner, data, session.services.clock(), session.services.on_deactivate)
        return _view(db, course_id, learner)


@router.post("/preview")
def preview_catalog(course_id: str, data: Outline, session: Current):
    with session.transaction() as (db, learner):
        require_course(db, learner, course_id, roles=EDITORS)
        text = data.text or course_outline(db, learner, course_id, data.versionId)
        draft = _view(db, course_id, learner)
        add_outline(draft["chapters"], text)
        try:
            _sections(Catalog.model_validate(draft))
        except ValidationError as exc:
            raise ApiError(422, "INVALID_OUTLINE", "请检查标题长度、章数及每节知识点数量。") from exc
        return draft
