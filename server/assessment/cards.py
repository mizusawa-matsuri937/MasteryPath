"""验证判分依据、签发与修订。所有写入复用调用方事务，不自行提交。"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from sqlite3 import Connection, IntegrityError, Row
from uuid import NAMESPACE_URL, uuid5

from server.context import ApiError, denied, identifier, timestamp
from server.inputs import has_content

from . import access


def invalid_card() -> ApiError:
    return ApiError(422, "INVALID_CARD", "题干、题型或判分依据不完整，请检查后重试。")


def _text(value: object, limit: int = 4000, *, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise invalid_card()
    if not has_content(value):
        if optional:
            return None
        raise invalid_card()
    return value.strip()


def validate_card(card: dict) -> dict:
    """确保单选的标签及正文不歧义。只接收题面字段，不接受模型决定来源、标识和范围。"""
    if not isinstance(card, dict) or set(card) - {
        "kind",
        "stem",
        "options",
        "correctAnswer",
        "explanation",
        "direction",
    }:
        raise invalid_card()
    kind = card.get("kind")
    if kind not in ("SINGLE", "SHORT", "OPEN"):
        raise invalid_card()
    correct = _text(card.get("correctAnswer"), optional=kind == "OPEN")
    choices = card.get("options", [])
    options = []
    if not isinstance(choices, list):
        raise invalid_card()
    if kind == "SINGLE":
        if not 2 <= len(choices) <= 30:
            raise invalid_card()
        seen = set()
        for option in choices:
            if not isinstance(option, dict) or set(option) != {"label", "text"}:
                raise invalid_card()
            label, body = _text(option["label"], 32), _text(option["text"], 1000)
            if label in seen or body in seen:
                raise invalid_card()
            seen.update((label, body))
            options.append({"label": label, "text": body})
        if correct not in seen:
            raise invalid_card()
    elif choices:
        raise invalid_card()
    return {
        "kind": kind,
        "stem": _text(card.get("stem")),
        "options": options,
        "correctAnswer": correct,
        "explanation": _text(card.get("explanation"), optional=True),
        "direction": _text(card.get("direction"), 1000, optional=True),
    }


def grade(version: Row, answer: str) -> str:
    """BR-04 的确定性判分。开放题不判断对错。"""
    if version["kind"] == "OPEN":
        return "ungraded"
    expected = version["correct_answer"]
    if version["kind"] == "SHORT":
        correct = " ".join(answer.split()) == " ".join(expected.split())
    else:
        correct = any(
            expected in (option["label"], option["text"])
            and answer.strip() in (option["label"], option["text"])
            for option in json.loads(version["options"])
        )
    return "correct" if correct else "incorrect"


def register(
    db: Connection, *, learner_id: str, scope_id: str, point_id: str, card: dict, origin: str, now: int
) -> str:
    data = validate_card(card)
    version = identifier()
    stored = db.execute(
        """INSERT INTO card_versions
           (id,scope_id,point_id,kind,stem,options,correct_answer,explanation,direction,origin,created_at,created_by)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            version,
            scope_id,
            point_id,
            data["kind"],
            data["stem"],
            json.dumps(data["options"], ensure_ascii=False),
            data["correctAnswer"],
            data["explanation"],
            data["direction"],
            origin,
            now,
            learner_id,
        ),
    )
    if stored.rowcount != 1:
        raise IntegrityError("未能保存题卡版本。")
    return version


def unavailable() -> ApiError:
    return ApiError(409, "CARD_UNAVAILABLE", "该题已暂停使用，请选择其他题目。")


def pause_card(db: Connection, card_version: str) -> None:
    changed = db.execute(
        "UPDATE card_versions SET status='REPORTED' WHERE id=? AND origin='AI' AND status!='RETIRED'",
        (card_version,),
    )
    if not changed.rowcount:
        raise unavailable()


def restore_card(db: Connection, card_version: str, card: dict, now: int) -> str:
    if not db.in_transaction:
        raise RuntimeError("题卡复核必须使用显式事务。")
    old = db.execute(
        "SELECT * FROM card_versions WHERE id=? AND origin='AI' AND status='REPORTED'", (card_version,)
    ).fetchone()
    if not old:
        raise unavailable()
    new_id = register(
        db,
        learner_id=old["created_by"],
        scope_id=old["scope_id"],
        point_id=old["point_id"],
        card=card,
        origin="AI",
        now=now,
    )
    retire_related(db, card_version, new_id)
    return new_id


def retire_related(db: Connection, old_version: str, replacement_version: str) -> None:
    """复核方已识别同题的报错版本。共用一次修订，保留各版历史，禁止跨范围或跨人。"""
    if not db.in_transaction:
        raise RuntimeError("题卡复核必须使用显式事务。")
    updated = db.execute(
        """UPDATE card_versions AS old SET status='RETIRED',replacement_id=?
           WHERE old.id=? AND old.status='REPORTED' AND old.origin='AI'
             AND EXISTS (SELECT 1 FROM card_versions AS revised
                         WHERE revised.id=? AND revised.status='ACTIVE' AND revised.origin='AI'
                           AND revised.scope_id=old.scope_id AND revised.point_id=old.point_id
                           AND revised.created_by=old.created_by)""",
        (replacement_version, old_version, replacement_version),
    )
    if not updated.rowcount:
        raise unavailable()


def load_version(db: Connection, card_version: str, *, latest: bool = False) -> Row:
    seen = set()
    while card_version not in seen:
        seen.add(card_version)
        row = db.execute("SELECT * FROM card_versions WHERE id=?", (card_version,)).fetchone()
        if not row:
            raise unavailable()
        if not latest or row["status"] != "RETIRED":
            return row
        card_version = row["replacement_id"]
    raise unavailable()


def public_card(binding: Row | dict, version: Row) -> dict:
    data = {
        "attemptId": binding["id"],
        "scopeId": binding["scope_id"],
        "pointId": binding["point_id"],
        "cardVersion": version["id"],
        "source": binding["source"],
        "kind": version["kind"],
        "stem": version["stem"],
        "options": json.loads(version["options"]),
        "status": version["status"],
        "origin": version["origin"],
        "createdAt": timestamp(binding["issued_at"]),
    }
    for col, key in (
        ("assignment_id", "assignmentId"),
        ("mistake_id", "mistakeId"),
        ("run_id", "runId"),
        ("parent_attempt_id", "parentAttemptId"),
    ):
        if binding[col]:
            data[key] = binding[col]
    return data


def require_submission(visibility: access.Visibility) -> None:
    if not visibility.can_submit:
        raise ApiError(409, "SUBMISSION_CLOSED", "当前不可提交，只能查看已有记录。")


@contextmanager
def _issue_savepoint(db: Connection) -> Iterator[None]:
    """上层可捕获拒绝继续写运行状态，保存点避免同时留下未签发的题卡版本。"""
    db.execute("SAVEPOINT issue_card")
    try:
        yield
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO issue_card")
        raise
    finally:
        if db.in_transaction:
            db.execute("RELEASE issue_card")


def issue(
    db: Connection,
    *,
    learner_id: str,
    scope_id: str,
    point_id: str,
    card: dict,
    source: str,
    now: int,
    assignment_id: str | None = None,
    mistake_id: str | None = None,
    run_id: str | None = None,
    parent_attempt_id: str | None = None,
    review_round_id: str | None = None,
) -> dict:
    if not db.in_transaction:
        raise RuntimeError("签发题卡必须使用显式事务。")
    access.require_point(db, learner_id, scope_id, point_id)
    if source not in ("TUTOR", "COACH", "SELF", "REVIEW", "ASSIGNMENT", "SIMILAR"):
        raise invalid_card()
    if (
        (source == "COACH" and not run_id)
        or (source == "ASSIGNMENT" and not assignment_id)
        or (source == "SIMILAR" and not mistake_id)
    ):
        raise invalid_card()
    if not isinstance(card, dict):
        raise invalid_card()
    version_id = card.get("cardVersion")
    if parent_attempt_id is not None:
        parent = db.execute(
            """SELECT * FROM attempts WHERE id=? AND learner_id=? AND scope_id=? AND point_id=?""",
            (parent_attempt_id, learner_id, scope_id, point_id),
        ).fetchone()
        if (
            not parent
            or source not in (parent["source"], "REVIEW")
            or (assignment_id, mistake_id, run_id)
            != (parent["assignment_id"], parent["mistake_id"], parent["run_id"])
            or version_id != load_version(db, parent["card_version"], latest=True)["id"]
        ):
            raise denied()
    if (source == "REVIEW" and parent_attempt_id is None) or (
        review_round_id is not None and source != "REVIEW"
    ):
        raise denied()
    with _issue_savepoint(db):
        if version_id is not None:
            if not isinstance(version_id, str):
                raise invalid_card()
            version = load_version(db, version_id)
            if (
                version["scope_id"] != scope_id
                or version["point_id"] != point_id
                or (version["origin"] != "TEACHER" and version["created_by"] != learner_id)
            ):
                raise denied()
            if version["status"] != "ACTIVE":
                raise unavailable()
        else:
            if source not in ("TUTOR", "COACH", "SELF", "SIMILAR"):
                raise invalid_card()
            origin = "SELF" if source == "SELF" else "AI"
            version_id = register(
                db,
                learner_id=learner_id,
                scope_id=scope_id,
                point_id=point_id,
                card=card,
                origin=origin,
                now=now,
            )
            version = load_version(db, version_id)
        # 仅从到期清单打开时，按服务端核验的轮次、原题和题版恢复同一份练习。
        # 即使主动重练的原题也来自复习，它仍有独立标识。
        if review_round_id is None:
            attempt_id = identifier()
        else:
            key = json.dumps([learner_id, review_round_id, parent_attempt_id, version_id])
            attempt_id = str(uuid5(NAMESPACE_URL, "masterypath:review:" + key))
        binding = {
            "id": attempt_id,
            "learner_id": learner_id,
            "scope_id": scope_id,
            "point_id": point_id,
            "card_version": version_id,
            "source": source,
            "assignment_id": assignment_id,
            "mistake_id": mistake_id,
            "run_id": run_id,
            "parent_attempt_id": parent_attempt_id,
            "issued_at": now,
        }
        pending = None
        if review_round_id is not None:
            pending = db.execute(
                """SELECT a.*,b.attempt_id AS answered FROM attempts a
                   LEFT JOIN answers b ON b.attempt_id=a.id WHERE a.id=?""",
                (attempt_id,),
            ).fetchone()
            if pending:
                if any(pending[k] != v for k, v in binding.items() if k != "issued_at"):
                    raise denied()
                if pending["answered"] is not None:
                    raise ApiError(409, "ATTEMPT_CONFLICT", "本轮复习已完成，请刷新清单。")
        require_submission(access.visibility(db, pending or binding, now))
        if pending:
            return public_card(pending, version)
        issued = db.execute(
            """INSERT INTO attempts(id,learner_id,scope_id,point_id,card_version,source,
                                   assignment_id,mistake_id,run_id,parent_attempt_id,issued_at)
               VALUES(:id,:learner_id,:scope_id,:point_id,:card_version,:source,
                      :assignment_id,:mistake_id,:run_id,:parent_attempt_id,:issued_at)""",
            binding,
        )
        if issued.rowcount != 1:
            raise IntegrityError("未能保存签发记录。")
        return public_card(binding, version)
