"""错题练习只继承原作业的答案限制，不能替代原作业交卷。"""

import json
from sqlite3 import Connection, Row

from learning.course import policy
from server.assessment.access import Visibility
from server.context import ApiError, denied

from .records import require_mistake, restricted


def _binding(db, binding, *, active):
    item = require_mistake(db, binding["learner_id"], binding["mistake_id"], active=active)
    if (
        item["scope_id"] != binding["scope_id"]
        or binding["assignment_id"] != item["assignment_id"]
        or binding["source"] not in ("SIMILAR", "REVIEW")
    ):
        raise denied()
    if active and binding["point_id"] != item["point_id"]:
        raise ApiError(409, "POINT_CHANGED", "错题的知识点已更正，请重新开始练习。")
    return item


def require_open(db: Connection, binding: Row | dict) -> None:
    _binding(db, binding, active=True)


def visibility(db: Connection, binding: Row | dict, now: int) -> Visibility:
    learner, scope, point = binding["learner_id"], binding["scope_id"], binding["point_id"]
    # 已删除或改点的练习只可查历史快照。未签发的候选不能借已存在的标识放行。
    known = db.execute(
        """SELECT 1 FROM attempts WHERE id=:id AND learner_id=:learner_id AND scope_id=:scope_id
           AND point_id=:point_id AND mistake_id=:mistake_id AND assignment_id IS :assignment_id
           AND card_version=:card_version AND source=:source""",
        dict(binding),
    ).fetchone()
    item = _binding(db, binding, active=not known)
    version = db.execute(
        """SELECT * FROM card_versions WHERE id=? AND scope_id=? AND point_id=?""",
        (binding["card_version"], scope, point),
    ).fetchone()
    if not version or version["origin"] not in ("AI", "TEACHER"):
        raise denied()
    if version["origin"] == "AI" and version["created_by"] != learner:
        raise denied()
    if (
        version["origin"] == "TEACHER"
        and not db.execute(
            "SELECT 1 FROM bank_versions WHERE card_version=?", (version["id"],)
        ).fetchone()
    ):
        raise denied()
    # 除了原任务权限，跨点和上架新作业后也检查题目本身。避免通过已签发旧题旁路。
    parts = [version["stem"], version["explanation"], version["direction"]]
    parts.extend(option["text"] for option in json.loads(version["options"]))
    if version["kind"] != "SINGLE":
        parts.append(version["correct_answer"])
    if policy.protected_text(db, learner, scope, "\n".join(part for part in parts if part), now):
        raise ApiError(403, "ANSWER_RESTRICTED", "此题与尚未开放的作业相关，暂不可练习。")
    blocked = restricted(db, item, now)
    # 分类点可多次更正。中途签发的变式仍按当时的知识点复核，防止改回初始点提前开放。
    if not blocked and point not in (
        item["point_id"],
        item["source_point_id"],
        item["assignment_point_id"],
    ):
        blocked = policy.authorize(db, learner, scope, point, None, None, now, active=False)[
            "restricted"
        ]
    current = point == item["point_id"] and item["deleted_at"] is None
    return Visibility(current, not blocked)
