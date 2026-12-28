"""构造向模型提供的最小上下文，以及按当前权限重新投影的客户端步骤。"""

from __future__ import annotations

from sqlite3 import Connection, Row

from learning.providers.remote import safe_for_chunk_export
from learning.tutor import shared
from server import retrieval
from server.context import ApiError, timestamp

from . import state
from .decision import RESTRICTED_HINT, Context


def recent_wrong(db: Connection, run: Row, now: int, *, attempt_id: str | None = None) -> dict | None:
    """只从同一人的同点、同来源已判错且未停推的题中选择，开放题不会进入。"""
    candidate = db.execute(
        """SELECT a.id FROM attempts a JOIN answers b ON a.id=b.attempt_id
           JOIN card_versions v ON v.id=a.card_version
           WHERE a.learner_id=? AND a.scope_id=? AND a.point_id=? AND a.assignment_id IS ?
             AND b.result='incorrect' AND v.status='ACTIVE' AND v.kind!='OPEN'
             AND (? IS NULL OR a.id=?)
           ORDER BY b.sequence DESC LIMIT 1""",
        (
            run["learner_id"],
            run["scope_id"],
            run["point_id"],
            run["assignment_id"],
            attempt_id,
            attempt_id,
        ),
    ).fetchone()
    if not candidate:
        return None
    return shared.assessment().get_attempt(db, run["learner_id"], candidate["id"], now)["card"]


def context(db: Connection, run: Row, point: dict, restricted: bool, now: int) -> Context:
    history = []
    for step in state.steps(db, run):
        brief = {"action": step["action"], "result": step["result"]}
        if not restricted and step["attempt_id"]:
            card = shared.assessment().get_attempt(db, run["learner_id"], step["attempt_id"], now)[
                "card"
            ]
            if card["status"] == "ACTIVE" and safe_for_chunk_export([card["stem"]]):
                brief["stem"] = card["stem"][:180]
        history.append(brief)
    wrong = None if restricted else recent_wrong(db, run, now)
    return Context(
        run["scope_id"],
        point["name"],
        point["type"],
        point["mastery"],
        run["target"],
        run["consecutive_wrong"],
        run["max_steps"],
        history,
        wrong["stem"][:300] if wrong and safe_for_chunk_export([wrong["stem"]]) else None,
        restricted,
    )


def _reading(db: Connection, learner: str, chunk_id: str, now: int) -> str:
    chunk = db.execute("SELECT version_id FROM chunks WHERE id=?", (chunk_id,)).fetchone()
    if chunk:
        try:
            item = retrieval.locate(db, learner, chunk["version_id"], chunk_id, now)
            location = f"第 {item['page']} 页" if item.get("page") else f"第 {item['paragraph']} 段"
            history = " · 历史版本" if item["historical"] else ""
            return (
                f"{item['libraryName']} · {item['name']} · 版本 {item['versionNumber']} · "
                f"{location}{history}\n{item['text']}"
            )
        except ApiError:
            pass
    return "来源不可用。"


def view(db: Connection, run: Row, restricted: bool, now: int) -> dict:
    result = {
        "runId": run["id"],
        "scopeId": run["scope_id"],
        "pointId": run["point_id"],
        "stepCount": run["step_count"],
        "maxSteps": run["max_steps"],
        "status": run["status"],
        "consecutiveWrong": run["consecutive_wrong"],
        "target": run["target"],
        "mastery": run["mastery"],
        "createdAt": timestamp(run["created_at"]),
        "steps": [],
    }
    if run["assignment_id"]:
        result["assignmentId"] = run["assignment_id"]
    if run["ended_at"] is not None:
        result.update(reason=run["reason"], endedAt=timestamp(run["ended_at"]))
    for step in state.steps(db, run):
        text = step["text"]
        data = {
            "number": step["number"],
            "action": step["action"],
            "createdAt": timestamp(step["created_at"]),
        }
        if restricted:
            text = RESTRICTED_HINT
        elif step["chunk_id"]:
            text += "\n" + _reading(db, run["learner_id"], step["chunk_id"], now)
        elif step["review_id"]:
            wrong = recent_wrong(db, run, now, attempt_id=step["review_id"])
            text = f"回想这道题「{wrong['stem']}」\n{text}" if wrong else "这道题目前不可用。"
        if step["attempt_id"]:
            item = shared.assessment().get_attempt(db, run["learner_id"], step["attempt_id"], now)
            data.update(card=item["card"], feedback=item["feedback"])
            if run["status"] == "WAITING_ANSWER" and step["number"] == run["step_count"]:
                result["pendingCard"] = item["card"]
        data["text"] = text
        result["steps"].append(data)
    return result
