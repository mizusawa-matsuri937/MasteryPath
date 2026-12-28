"""按题面和判分依据归并 AI 题。提示、解析与作答标识不决定是否为同题。"""

import hashlib
import json
from sqlite3 import Connection, Row
from unicodedata import normalize

from server.context import ApiError, denied


def _basis(kind: str, stem: str, options: list[dict], correct: str | None) -> tuple:
    # 保留运算符、大小写及选项的标签对应关系，避免把 1+2 和 1-2 当成同题。
    wording = normalize("NFC", " ".join(stem.split()))
    choices = tuple(sorted((x["label"], x["text"]) for x in options))
    if kind == "SINGLE":
        correct = next((label for label, body in choices if correct in (label, body)), correct)
    else:
        correct = " ".join((correct or "").split())
    return (kind, wording, choices, correct)


def _stored(row: Row) -> tuple:
    return _basis(row["kind"], row["stem"], json.loads(row["options"]), row["correct_answer"])


def _versions(db: Connection, learner: str, scope: str, point: str, kind: str) -> list[Row]:
    # 私人题永远不借用另一个出题者的版本。相同教师题、自测题均不在此集合内。
    return db.execute(
        """SELECT * FROM card_versions WHERE scope_id=? AND point_id=? AND kind=?
           AND created_by=? AND origin='AI' ORDER BY rowid DESC""",
        (scope, point, kind, learner),
    ).fetchall()


def related(db: Connection, learner: str, card: dict) -> tuple[str, list[str]]:
    rows = _versions(db, learner, card["scopeId"], card["pointId"], card["kind"])
    original = next((row for row in rows if row["id"] == card["cardVersion"]), None)
    if not original:
        raise denied()
    if original["status"] == "RETIRED":
        raise ApiError(409, "CARD_UNAVAILABLE", "原题已被更正，请在最新题卡上反馈。")
    basis = _stored(original)
    digest = hashlib.sha256(json.dumps(basis, ensure_ascii=False).encode()).hexdigest()
    versions = [row["id"] for row in rows if row["status"] != "RETIRED" and _stored(row) == basis]
    return digest, versions


def reusable(db: Connection, learner: str, scope: str, point: str, canonical: dict) -> str | None:
    rows = _versions(db, learner, scope, point, canonical["kind"])
    basis = _basis(
        canonical["kind"], canonical["stem"], canonical["options"], canonical["correctAnswer"]
    )
    restored = {row["replacement_id"] for row in rows if row["status"] == "RETIRED"}
    exact = None
    approved = None
    held = False
    reported = False
    for row in rows:
        other = _stored(row)
        if other[:3] != basis[:3]:
            continue
        if row["status"] in ("REPORTED", "RETIRED"):
            held = True
            if row["status"] == "REPORTED" and other == basis:
                reported = True
        elif other == basis:
            if row["id"] in restored:
                # 总是使用经复核的解析和方向，丢弃本次候选附带的未审文字。
                approved = approved or row["id"]
            elif (
                row["explanation"] == canonical["explanation"]
                and row["direction"] == canonical["direction"]
            ):
                exact = exact or row["id"]
    if reported or (held and not approved):
        raise ApiError(409, "CARD_REPORTED", "该题仍未通过复核，请换一道题。")
    return approved or exact
