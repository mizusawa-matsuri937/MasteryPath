"""BR-13。同一数据库快照核对本人与原始范围，读写均按最新有效期限判断。"""

import json
from sqlite3 import Connection, Row

from server.assessment import access
from server.assessment.access import Visibility
from server.context import ApiError, denied

from .protection import matches, safe_hint, version_contains

# 提示开启时一律保护，关闭时以该学生对该份作业该题的真实提交为准。
# 查询裸知识点、无绑定问答和独立资料时使用。绑定题卡的反馈按本轮精确计算。
_LOCKED = """
    SELECT DISTINCT v.* FROM assignment_cards ac
    JOIN assignments a ON ac.assignment_id=a.id AND ac.scope_id=a.scope_id
    JOIN card_versions v ON v.id=ac.card_version
    WHERE a.scope_id=:scope AND a.deadline>:now
    AND (a.hint_mode=1 OR a.starts_at>:now OR NOT EXISTS (
        SELECT 1 FROM answers b WHERE b.attempt_id=(
            SELECT t.id FROM attempts t WHERE t.learner_id=:learner AND t.scope_id=a.scope_id
              AND t.assignment_id=a.id AND t.card_version=ac.card_version AND t.source='ASSIGNMENT'
            ORDER BY t.issued_at DESC,t.rowid DESC LIMIT 1
        )
    ))
"""


def _locked(db, learner, scope, now, *, point=None, assignment=None, first=False):
    sql = _LOCKED
    if point is not None:
        sql += " AND ac.point_id=:point"
    if assignment is not None:
        sql += " AND a.id=:assignment"
    if first:
        sql += " LIMIT 1"
    return db.execute(
        sql,
        {"scope": scope, "learner": learner, "now": now, "point": point, "assignment": assignment},
    )


def _personal(db, learner, scope):
    return access.require_scope(db, learner, scope) == "PATH"


def _restricted() -> ApiError:
    return ApiError(403, "ANSWER_RESTRICTED", "本班作业仍在提示期，暂不可查看相关答案或原件。")


def _assignment(db, scope, point, assignment, version=None):
    row = db.execute(
        """SELECT a.* FROM assignments a
           JOIN assignment_cards ac ON ac.assignment_id=a.id AND ac.scope_id=a.scope_id
           WHERE a.scope_id=? AND a.id=? AND ac.point_id=?
             AND (? IS NULL OR ac.card_version=?) LIMIT 1""",
        (scope, assignment, point, version, version),
    ).fetchone()
    if not row:
        raise denied()
    return row


def window(assignment: Row, now: int, submitted: bool) -> Visibility:
    return Visibility(
        can_submit=assignment["starts_at"] <= now < assignment["deadline"],
        can_explain=now >= assignment["deadline"]
        or (now >= assignment["starts_at"] and not assignment["hint_mode"] and submitted),
    )


def _ordinary_locked(db, learner, scope, point, version, now) -> bool:
    """无来源卡片若与作业同点，或跨点重现其完整题目与答案，均暂停下发和回显。"""
    if _locked(db, learner, scope, now, point=point, first=True).fetchone():
        return True
    row = db.execute(
        "SELECT * FROM card_versions WHERE id=? AND scope_id=? AND point_id=?",
        (version, scope, point),
    ).fetchone()
    if not row or row["origin"] != "AI" or row["created_by"] != learner:
        raise denied()
    material = [row["stem"], row["explanation"], row["direction"]]
    material.extend(item["text"] for item in json.loads(row["options"]))
    if row["kind"] != "SINGLE":
        material.append(row["correct_answer"])
    text = "\n".join(part for part in material if part)
    return matches(text, _locked(db, learner, scope, now))


def require_review(db: Connection, binding: Row, now: int) -> None:
    """新复习轮只能从本人真实到期且同源的任务发起，不能将原作业重练伪装为复习。"""
    learner, scope, point = binding["learner_id"], binding["scope_id"], binding["point_id"]
    access.require_point(db, learner, scope, point)
    if binding["source"] not in ("ASSIGNMENT", "REVIEW") or binding["mistake_id"] is not None:
        raise denied()
    task = _assignment(db, scope, point, binding["assignment_id"], binding["card_version"])
    due = db.execute(
        """SELECT 1 FROM review_rounds r
           JOIN attempts original ON original.id=r.opened_by
           JOIN attempts parent ON parent.id=? AND parent.learner_id=r.learner_id
             AND parent.scope_id=r.scope_id AND parent.point_id=r.point_id
           JOIN answers b ON b.attempt_id=parent.id
           WHERE r.learner_id=? AND r.scope_id=? AND r.point_id=?
             AND r.status='SCHEDULED' AND r.due_at<=?
             AND original.assignment_id=? AND original.mistake_id IS NULL
             AND parent.assignment_id=original.assignment_id AND parent.card_version=?
             AND parent.source IN ('ASSIGNMENT','REVIEW') AND b.result!='ungraded'""",
        (binding["id"], learner, scope, point, now, task["id"], binding["card_version"]),
    ).fetchone()
    if not due or now < task["starts_at"]:
        raise ApiError(409, "REVIEW_NOT_DUE", "请从当前到期的复习任务进入。")


def _review_access(db, binding, now):
    # 已签发的独立练习在完成后仍要能读取。此时原排期可能已结清，不能再要求其到期。
    known = db.execute(
        """SELECT 1 FROM attempts WHERE id=:id AND learner_id=:learner_id AND scope_id=:scope_id
           AND point_id=:point_id AND source='REVIEW' AND assignment_id=:assignment_id
           AND card_version=:card_version AND parent_attempt_id=:parent_attempt_id""",
        dict(binding),
    ).fetchone()
    if known:
        return
    parent = db.execute(
        """SELECT * FROM attempts WHERE id=:parent_attempt_id AND learner_id=:learner_id
           AND scope_id=:scope_id AND point_id=:point_id AND card_version=:card_version
           AND assignment_id=:assignment_id""",
        dict(binding),
    ).fetchone()
    if not parent:
        raise denied()
    require_review(db, parent, now)


def visibility(db: Connection, binding: Row | dict, now: int) -> Visibility:
    """供签发、作答、重发和历史反馈使用。binding 由服务端创建或取自 attempts。"""
    learner, scope, point = binding["learner_id"], binding["scope_id"], binding["point_id"]
    origin, assignment = binding["source"], binding["assignment_id"]
    if binding["mistake_id"] is not None:
        from learning.mistakes.access import visibility as mistake_visibility

        return mistake_visibility(db, binding, now)
    if origin == "SIMILAR":
        raise denied()
    access.require_point(db, learner, scope, point, active=False)
    if _personal(db, learner, scope):
        if assignment is not None or origin == "ASSIGNMENT":
            raise denied()
        return Visibility(True, True)
    if origin == "SELF":
        raise denied()
    if assignment is None:
        if origin == "ASSIGNMENT":
            raise denied()
        locked = _ordinary_locked(db, learner, scope, point, binding["card_version"], now)
        return Visibility(not locked, not locked)
    if origin not in ("ASSIGNMENT", "REVIEW"):
        raise denied()
    task = _assignment(db, scope, point, assignment, binding["card_version"])
    submitted = db.execute(
        """SELECT 1 FROM attempts t JOIN answers b ON b.attempt_id=t.id
           WHERE t.id=? AND t.learner_id=? AND t.assignment_id=? AND t.card_version=?""",
        (binding["id"], learner, assignment, binding["card_version"]),
    ).fetchone()
    view = window(task, now, bool(submitted))
    if origin == "REVIEW":
        _review_access(db, binding, now)
        return Visibility(now >= task["starts_at"], view.can_explain)
    return view


def _attempt(db, learner, scope, point, assignment, attempt):
    row = db.execute(
        "SELECT * FROM attempts WHERE id=? AND learner_id=? AND scope_id=? AND point_id=?",
        (attempt, learner, scope, point),
    ).fetchone()
    if not row or (assignment is not None and row["assignment_id"] != assignment):
        raise denied()
    return row


def authorize(
    db: Connection,
    learner_id: str,
    scope_id: str,
    point_id: str,
    assignment_id: str | None,
    attempt_id: str | None,
    now: int,
    *,
    active: bool = True,
) -> dict:
    """导师、教练、历史每次读取前恢复真实题源，不允许用另一个班级或作业替代。"""
    access.require_point(db, learner_id, scope_id, point_id, active=active)
    blocked = None
    item = None
    if attempt_id is not None:
        item = _attempt(db, learner_id, scope_id, point_id, assignment_id, attempt_id)
        assignment_id = item["assignment_id"]
        if not visibility(db, item, now).can_explain:
            blocked = db.execute(
                "SELECT * FROM card_versions WHERE id=?", (item["card_version"],)
            ).fetchone()
            if not blocked:
                raise denied()
    elif _personal(db, learner_id, scope_id):
        if assignment_id is not None:
            raise denied()
    else:
        if assignment_id is not None:
            _assignment(db, scope_id, point_id, assignment_id)
        blocked = _locked(
            db, learner_id, scope_id, now, point=point_id, assignment=assignment_id, first=True
        ).fetchone()
    # 同点另一题仍受限时，不能借已解禁的题发自由提问。两份作业使用同一
    # 题版时按当前绑定独立判断，旧作答和合法历史的读取权限不随新作业改变。
    guided = False
    if active and assignment_id is not None and not blocked:
        allowed = (
            {item["card_version"]}
            if item is not None
            else {
                row[0]
                for row in db.execute(
                    "SELECT card_version FROM assignment_cards WHERE assignment_id=? AND point_id=?",
                    (assignment_id, point_id),
                )
            }
        )
        guided = any(
            row["id"] not in allowed for row in _locked(db, learner_id, scope_id, now, point=point_id)
        )
    return {
        "restricted": blocked is not None or guided,
        "assignmentId": assignment_id,
        "hint": safe_hint(blocked) if blocked else None,
    }


def has_restricted(db: Connection, learner_id: str, scope_id: str, now: int) -> bool:
    if _personal(db, learner_id, scope_id):
        return False
    return _locked(db, learner_id, scope_id, now, first=True).fetchone() is not None


def protected_text(
    db: Connection,
    learner_id: str,
    scope_id: str,
    text: str,
    now: int,
    *,
    assignment_id: str | None = None,
    attempt_id: str | None = None,
) -> bool:
    """自由输入跨点复述和输出的补充检查。不能代替同点来源限制。"""
    if _personal(db, learner_id, scope_id):
        return False
    allowed = None
    if attempt_id is not None:
        row = db.execute(
            "SELECT * FROM attempts WHERE id=? AND scope_id=? AND learner_id=?",
            (attempt_id, scope_id, learner_id),
        ).fetchone()
        if not row or (assignment_id is not None and row["assignment_id"] != assignment_id):
            raise denied()
        if row["assignment_id"] and visibility(db, row, now).can_explain:
            allowed = row["card_version"]
    return matches(text, (r for r in _locked(db, learner_id, scope_id, now) if r["id"] != allowed))


def filter_materials(db: Connection, learner_id: str, version_ids: list[str], now: int) -> list[str]:
    """在库的普通授权之外，单独过滤含未开放题面、答案、解析的课程资料版本。"""
    from server.courses import require_course

    if not version_ids:
        return []
    rows = db.execute(
        """SELECT v.id,l.owner_id,c.course_id FROM document_versions v
           JOIN documents d ON d.id=v.document_id JOIN libraries l ON l.id=d.library_id
           LEFT JOIN course_libraries c ON c.library_id=l.id
           WHERE v.id IN (SELECT value FROM json_each(?))""",
        (json.dumps(version_ids),),
    )
    allowed = set()
    protections = {}
    for version, owner, scope in rows:
        if scope is None:
            if owner == learner_id:
                allowed.add(version)
            continue
        if scope not in protections:
            role = require_course(db, learner_id, scope)
            protections[scope] = list(_locked(db, learner_id, scope, now)) if role == "STUDENT" else []
        locked = protections[scope]
        if not locked or not version_contains(db, version, locked):
            allowed.add(version)
    return [v for v in version_ids if v in allowed]


def require_material(db: Connection, learner_id: str, version_id: str, now: int) -> None:
    if not filter_materials(db, learner_id, [version_id], now):
        raise _restricted()
