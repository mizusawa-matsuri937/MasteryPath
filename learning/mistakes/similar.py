"""从当前获准的教师题中优先抽题，缺额经独立复算后再交统一作答端口签发。"""

import json
from dataclasses import dataclass
from sqlite3 import Connection, Row

from fastapi import APIRouter
from pydantic import Field

from learning.course import bank, policy
from learning.providers.remote import safe_for_chunk_export
from learning.tutor import cards, identity, shared
from server.context import ApiError, Current, denied
from server.inputs import Input, ObjectId

from . import records
from .similar_generation import verified, wording

router = APIRouter()


class Practice(Input):
    count: int = Field(default=1, ge=1, le=3)


@dataclass(frozen=True)
class Target:
    learner: str
    mistake: str
    revision: int
    scope: str
    point: str
    point_name: str
    assignment: str | None

    def protected(self, db: Connection, text: str, now: int) -> bool:
        return policy.protected_text(db, self.learner, self.scope, text, now)

    def binding(self, now: int) -> dict:
        return {
            "learner_id": self.learner,
            "scope_id": self.scope,
            "point_id": self.point,
            "source": "SIMILAR",
            "assignment_id": self.assignment,
            "mistake_id": self.mistake,
            "now": now,
        }


def _target(db: Connection, learner: str, mistake: str, *, previous: Target | None = None):
    if previous and previous.learner != learner:
        raise denied()
    row = records.require_mistake(db, learner, mistake)
    point = shared.assessment().require_point(db, learner, row["scope_id"], row["point_id"])
    target = Target(
        learner,
        mistake,
        row["revision"],
        row["scope_id"],
        row["point_id"],
        point["name"],
        row["assignment_id"],
    )
    if previous and previous != target:
        raise ApiError(409, "REVISION_CONFLICT", "错题或知识点已更新，请重新选择同类题。")
    return row, target


def _select(db: Connection, row: Row, target: Target, now: int, count: int):
    # 题干可能经过校对；同时排除真实来源题版和已修订的同题面。
    seen = {wording(row["stem"])}
    for original in db.execute(
        """SELECT v.stem FROM attempts a JOIN card_versions v ON v.id=a.card_version
           WHERE a.learner_id=? AND a.scope_id=? AND a.id IN (?,?)""",
        (target.learner, target.scope, row["attempt_id"], row["assignment_attempt_id"]),
    ):
        seen.add(wording(original["stem"]))
    versions = []
    for version in bank.available_versions(db, target.learner, target.scope, target.point, now=now):
        stem = wording(version["stem"])
        if not stem or stem in seen:
            continue
        details = {
            "kind": version["kind"],
            "stem": version["stem"],
            "options": json.loads(version["options"]),
            "correctAnswer": version["correct_answer"],
            "explanation": version["explanation"],
            "direction": version["direction"],
        }
        if target.protected(db, cards.content(details), now):
            continue
        versions.append(version["id"])
        seen.add(stem)
        if len(versions) == count:
            break
    return versions, seen


def _can_generate(db: Connection, row: Row, target: Target, now: int) -> bool:
    return (
        not records.restricted(db, row, now)
        and not target.protected(db, target.point_name, now)
        and safe_for_chunk_export([target.point_name])
    )


def _candidate(db: Connection, target: Target, draft: dict, now: int) -> bool:
    if target.protected(db, cards.content(draft), now):
        return False
    try:
        checked = shared.assessment().validate_card(draft)
        identity.reusable(db, target.learner, target.scope, target.point, checked)
    except ApiError as exc:
        if exc.code in {"CARD_REPORTED", "INVALID_CARD"}:
            return False
        raise
    return True


def _issue_generated(db, target, drafts, now):
    """最终签发时如果候选已停推或受限，整组生成题撤回，保留已签发的教师题。"""
    db.execute("SAVEPOINT verified_variants")
    try:
        return [cards.issue_generated(db, card=draft, **target.binding(now)) for draft in drafts]
    except ApiError as exc:
        db.execute("ROLLBACK TO verified_variants")
        if exc.code in {"CARD_REPORTED", "INVALID_CARD", "CARD_UNAVAILABLE", "ANSWER_RESTRICTED"}:
            return []
        raise
    finally:
        db.execute("RELEASE verified_variants")


@router.post("/mistakes/{mistake_id}/similar", status_code=201)
def similar(mistake_id: ObjectId, data: Practice, session: Current):
    with session.transaction() as (db, learner):
        now = session.services.clock()
        row, target = _target(db, learner, mistake_id)
        teachers, seen = _select(db, row, target, now, data.count)
        missing = data.count - len(teachers)
        chat = shared.get_chat(db) if missing and _can_generate(db, row, target, now) else None

    def allowed(candidate: dict | None) -> bool:
        with session.transaction() as (source, actor):
            current, _ = _target(source, actor, mistake_id, previous=target)
            instant = session.services.clock()
            return _can_generate(source, current, target, instant) and (
                candidate is None or _candidate(source, target, candidate, instant)
            )

    generated = verified(chat, target.point_name, missing, seen, allowed) if chat else []
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        row, _ = _target(db, learner, mistake_id, previous=target)
        # 生成期间可能有新教师题、题版修订或作业延期，最终结果以本次事务为准。
        teachers, seen = _select(db, row, target, now, data.count)
        items = [
            shared.assessment().issue(db, card={"cardVersion": version}, **target.binding(now))
            for version in teachers
        ]
        missing = data.count - len(items)
        approved = [d for d in generated if wording(d["stem"]) not in seen][:missing]
        if (
            approved
            and _can_generate(db, row, target, now)
            and all(_candidate(db, target, d, now) for d in approved)
        ):
            items.extend(_issue_generated(db, target, approved, now))
        result = {"items": items}
        if not items:
            result["notice"] = "暂时没有可用的同类题，请先回看本课资料。"
        elif any(card["origin"] == "AI" for card in items):
            result["notice"] = "AI 生成，仅供参考。"
        elif len(items) < data.count:
            result["notice"] = f"本次有 {len(items)} 道可用教师题，未补充生成题。"
        return result
