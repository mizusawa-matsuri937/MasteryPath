"""私人路径与知识地图。修订、关联、停用通知和历史快照同次提交。"""

import json
from sqlite3 import Connection, Row

from fastapi import APIRouter

from .context import ApiError, Current, DeactivateHook, denied, identifier, timestamp
from .inputs import ModuleInput, PathInput, PathUpdate
from .libraries import set_libraries
from .review import display, for_scope

router = APIRouter()


def require_path(db: Connection, learner: str, path: str) -> Row:
    row = db.execute("SELECT * FROM paths WHERE id=? AND owner_id=?", (path, learner)).fetchone()
    if not row:
        raise denied()
    return row


def _path_view(db: Connection, row: Row) -> dict:
    path = row["id"]
    libraries = [
        lib["library_id"]
        for lib in db.execute(
            "SELECT library_id FROM scope_libraries WHERE scope_id=? ORDER BY ordinal", (path,)
        )
    ]
    modules = {
        mod["id"]: {"id": mod["id"], "title": mod["title"], "points": []}
        for mod in db.execute("SELECT id,title FROM modules WHERE scope_id=? ORDER BY ordinal", (path,))
    }
    states = for_scope(db, row["owner_id"], path)
    active = False
    for point in db.execute("SELECT * FROM points WHERE scope_id=? ORDER BY ordinal", (path,)):
        modules[point["module_id"]]["points"].append(
            {
                "id": point["id"],
                "name": point["name"],
                "type": point["type"],
                "active": bool(point["active"]),
                **states.get(point["id"], display(None)),
            }
        )
        active = active or bool(point["active"])
    return {
        "id": path,
        "topic": row["topic"],
        "goal": row["goal"],
        "revision": row["revision"],
        "libraryIds": libraries,
        "modules": list(modules.values()),
        "createdAt": timestamp(row["created_at"]),
        "status": "ACTIVE" if active else "DRAFT",
    }


def _record(db: Connection, learner: str, path: str, now: int) -> dict:
    view = _path_view(db, require_path(db, learner, path))
    db.execute(
        "INSERT INTO path_revisions(path_id,revision,saved_at,snapshot) VALUES (?,?,?,?)",
        (path, view["revision"], now, json.dumps(view, ensure_ascii=False, separators=(",", ":"))),
    )
    return view


def _save_map(
    db: Connection,
    scope: str,
    learner_id: str,
    modules: list[ModuleInput],
    now: int,
    on_deactivate: DeactivateHook | None,
) -> None:
    old_modules = {r[0] for r in db.execute("SELECT id FROM modules WHERE scope_id=?", (scope,))}
    old_points = dict(db.execute("SELECT id,active FROM points WHERE scope_id=?", (scope,)))
    incoming_modules = [m.id for m in modules if m.id is not None]
    incoming_points = [p.id for m in modules for p in m.points if p.id is not None]
    if len(incoming_modules) != len(set(incoming_modules)) or len(incoming_points) != len(
        set(incoming_points)
    ):
        raise ApiError(422, "DUPLICATE_NODE", "地图中存在重复标识。")
    if set(incoming_modules) - old_modules or set(incoming_points) - old_points.keys():
        raise denied()
    if old_points.keys() - set(incoming_points):
        raise ApiError(422, "POINT_OMITTED", "已保存的知识点需确认停用并保留原标识。")
    if sum(len(m.points) for m in modules) > 5000:
        raise ApiError(422, "MAP_TOO_LARGE", "单条路径最多可保存 5000 个知识点。")

    states = for_scope(db, learner_id, scope)
    for node in (p for mod in modules for p in mod.points):
        expected = states.get(node.id, display(None))
        supplied = node.model_fields_set.intersection(expected)
        if supplied and (not node.id or any(getattr(node, k) != expected[k] for k in supplied)):
            raise ApiError(422, "READ_ONLY_PROGRESS", "地图不能修改掌握度或复习排期。")

    # 在同一事务内腾出合法序号，允许交换位置及跨模块移动，同时保留原外键。
    db.execute(
        "UPDATE modules SET ordinal=ordinal+? WHERE scope_id=?",
        (len(modules) + len(old_modules) + 1, scope),
    )
    db.execute(
        "UPDATE points SET ordinal=ordinal+? WHERE scope_id=?",
        (len(old_points) + 501, scope),
    )
    for ordinal, mod in enumerate(modules, 1):
        module_id = mod.id or identifier()
        if mod.id is None:
            db.execute(
                "INSERT INTO modules(id,scope_id,title,ordinal) VALUES (?,?,?,?)",
                (module_id, scope, mod.title, ordinal),
            )
        else:
            db.execute(
                "UPDATE modules SET title=?,ordinal=? WHERE scope_id=? AND id=?",
                (mod.title, ordinal, scope, module_id),
            )
        for pos, point in enumerate(mod.points, 1):
            values = (
                module_id,
                point.name,
                point.type,
                point.active,
                pos,
                scope,
                point.id or identifier(),
            )
            if point.id is None:
                db.execute(
                    "INSERT INTO points(module_id,name,type,active,ordinal,scope_id,id) VALUES (?,?,?,?,?,?,?)",
                    values,
                )
            else:
                if old_points[point.id] and not point.active and on_deactivate:
                    on_deactivate(db, scope, point.id, now)
                db.execute(
                    """UPDATE points SET module_id=?,name=?,type=?,active=?,ordinal=?
                       WHERE scope_id=? AND id=?""",
                    values,
                )
    db.executemany(
        "DELETE FROM modules WHERE scope_id=? AND id=?",
        ((scope, old) for old in old_modules - set(incoming_modules)),
    )


@router.get("/paths")
def list_paths(session: Current):
    with session.transaction() as (db, learner):
        rows = db.execute(
            "SELECT * FROM paths WHERE owner_id=? ORDER BY created_at DESC,rowid DESC", (learner,)
        )
        return {"items": [_path_view(db, row) for row in rows]}


@router.get("/paths/{path}")
def read_path(path: str, session: Current):
    with session.transaction() as (db, learner):
        return _path_view(db, require_path(db, learner, path))


@router.post("/paths", status_code=201)
def create_path(data: PathInput, session: Current):
    path = identifier()
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        db.execute("INSERT INTO scopes(id,kind) VALUES (?, 'PATH')", (path,))
        db.execute(
            "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES (?,?,?,?,1,?)",
            (path, learner, data.topic, data.goal, now),
        )
        set_libraries(db, learner, path, data.libraryIds)
        return _record(db, learner, path, now)


@router.put("/paths/{path}")
def save_path(path: str, data: PathUpdate, session: Current):
    with session.transaction(write=True) as (db, learner):
        row = require_path(db, learner, path)
        if row["revision"] != data.revision:
            raise ApiError(409, "REVISION_CONFLICT", "已有更新，请重新读取后再保存。")
        now = session.services.clock()
        set_libraries(db, learner, path, data.libraryIds)
        _save_map(db, path, learner, data.modules, now, session.services.on_deactivate)
        db.execute(
            "UPDATE paths SET topic=?, goal=?, revision=revision+1 WHERE id=?",
            (data.topic, data.goal, path),
        )
        return _record(db, learner, path, now)
