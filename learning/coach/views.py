"""构造向模型提供的最小上下文，以及按当前权限重新投影的客户端步骤。"""

from __future__ import annotations

from sqlite3 import Connection, Row

from learning.providers.remote import safe_for_chunk_export
from learning.tutor import cards, shared
from server import retrieval
from server.context import ApiError, timestamp

from . import state
from .decision import RESTRICTED_HINT, Context


def guidance(auth: dict) -> str | None:
    if auth["restricted"]:
        return "作业提示模式。" + shared.safe_hint(auth.get("hint"))
    return None


def protected(db: Connection, run: Row, text: str, now: int) -> bool:
    from learning.course import policy

    return policy.protected_text(
        db,
        run["learner_id"],
        run["scope_id"],
        text,
        now,
        assignment_id=run["assignment_id"],
        attempt_id=run["context_attempt_id"],
    )


def submission(db: Connection, run: Row, attempt_id: str, now: int) -> dict | None:
    item = shared.readable_attempt(db, run["learner_id"], attempt_id, now)
    if not item:
        return None
    body = cards.content({**item["card"], **(item["feedback"] or {})})
    return None if protected(db, run, body, now) else item


def recent_wrong(db: Connection, run: Row, now: int, *, attempt_id: str | None = None) -> dict | None:
    """只从同一人的同点、同来源已判错且未停推的题中选择，开放题不会进入。"""
    if run["assignment_id"] and run["context_attempt_id"]:
        if attempt_id and attempt_id != run["context_attempt_id"]:
            return None
        attempt_id = run["context_attempt_id"]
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
    item = submission(db, run, candidate["id"], now)
    return item["card"] if item else None


def context(db: Connection, run: Row, point: dict, hint: str | None, now: int) -> Context:
    history = []
    for step in state.steps(db, run):
        brief = {"action": step["action"], "result": step["result"]}
        if not hint and step["attempt_id"]:
            item = submission(db, run, step["attempt_id"], now)
            card = item["card"] if item else None
            if card and card["status"] == "ACTIVE" and safe_for_chunk_export([card["stem"]]):
                brief["stem"] = card["stem"][:180]
        history.append(brief)
    wrong = None if hint else recent_wrong(db, run, now)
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
        hint,
        bool(run["assignment_id"]),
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


def view(db: Connection, run: Row, hint: str | None, now: int) -> dict:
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
    if run["context_attempt_id"]:
        result["attemptId"] = run["context_attempt_id"]
    if run["ended_at"] is not None:
        result.update(reason=run["reason"], endedAt=timestamp(run["ended_at"]))
    for step in state.steps(db, run):
        text = step["text"]
        data = {
            "number": step["number"],
            "action": step["action"],
            "createdAt": timestamp(step["created_at"]),
        }
        if hint:
            text = "请回到作业题卡继续独立作答。" if step["action"] == "END" else hint
        elif step["chunk_id"]:
            text += "\n" + _reading(db, run["learner_id"], step["chunk_id"], now)
        elif step["review_id"]:
            wrong = recent_wrong(db, run, now, attempt_id=step["review_id"])
            text = f"回想这道题「{wrong['stem']}」\n{text}" if wrong else "这道题目前不可用。"
        if not hint and protected(db, run, text, now):
            text = RESTRICTED_HINT
        if not hint and step["attempt_id"]:
            item = submission(db, run, step["attempt_id"], now)
            if item:
                data.update(card=item["card"], feedback=item["feedback"])
                if run["status"] == "WAITING_ANSWER" and step["number"] == run["step_count"]:
                    result["pendingCard"] = item["card"]
            else:
                text = RESTRICTED_HINT
        data["text"] = text
        result["steps"].append(data)
    return result
