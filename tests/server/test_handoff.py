"""校验 M2 的输入契约，排期与判分逻辑由 DEV-005 独立验证。"""

import json
from datetime import datetime, timedelta

from server.db import ROOT


def test_handoff_is_consistent_and_contains_no_grading_basis_in_public_card():
    data = json.loads((ROOT / "fixtures/m2/assessment.json").read_text())
    clock = data["clock"]
    saved, due, first, second = (
        datetime.fromisoformat(clock[key])
        for key in ("savedAt", "atDue", "afterFirstSuccess", "afterSecondSuccess")
    )
    assert int(saved.timestamp() * 1000) == clock["utcMillis"]
    assert saved < datetime.fromisoformat(clock["beforeDue"]) < due
    assert (due - saved, first - due, second - first) == (
        timedelta(minutes=10),
        timedelta(days=1),
        timedelta(days=6),
    )
    assert data["submit"] == data["replay"]["same"]["request"]
    assert set(data["submit"]) == {"attemptId", "answer"}
    assert data["feedback"]["dueAt"] == data["savedEvent"]["dueAt"] == clock["atDue"]
    assert (
        data["publicCard"]["attemptId"] == data["savedEvent"]["attemptId"] == data["submit"]["attemptId"]
    )
    assert data["replay"]["activeRetry"]["attemptId"] != data["submit"]["attemptId"]
    assert not {"correctAnswer", "explanation", "learnerId"}.intersection(data["publicCard"])
    assert data["reviewsBeforeDue"] == {"items": []}
    assert len(data["reviewsAtDue"]["items"]) == 1
    assert data["reviewsAtDue"]["items"][0]["pointId"] == data["initial"]["pointId"]
    assert {source["source"] for source in data["serverSources"]} == {
        "SELF",
        "TUTOR",
        "COACH",
        "ASSIGNMENT",
        "SIMILAR",
        "REVIEW",
    }
