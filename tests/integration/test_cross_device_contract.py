"""Verify the independently authored Web, course and platform examples agree."""

import json
from pathlib import Path


def test_m4_handoff_uses_one_server_binding_and_rechecks_the_deadline():
    folder = Path(__file__).resolve().parents[2] / "fixtures/m4"

    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    client = read("web.json")
    policies = read("learning-origin.json")
    provider = read("identity.json")
    card = client["card"]
    assert {k: card[k] for k in policies["origin"]} == policies["origin"]
    assert client["miniSubmit"] == client["webReplay"] == policies["submit"]
    assert client["restrictedFeedback"] == policies["saved"]
    assert {"correctAnswer", "explanation", "referenceAnswer"}.isdisjoint(client["restrictedFeedback"])
    assert provider["crossClient"]["attemptId"] == card["attemptId"]
    assert provider["crossClient"]["submittedAnswer"] == client["miniSubmit"]["answer"]
    assert provider["crossClient"]["submittedBy"] == policies["actor"]
    assert card["attemptId"] in client["links"]["question"]
    assert card["assignmentId"] in client["links"]["assignment"]
    assert card["assignmentId"] == policies["similar"]["assignmentId"]
    assert policies["similar"]["mistakeId"] == policies["confirmation"]["mistakeId"]
    for key, moment in zip(("afterExtension", "closed"), policies["retries"], strict=True):
        assert client[key]["at"] == moment["at"]
        assert client[key]["canExplain"] == moment["canExplain"]
        assert moment["sameSnapshot"]
    [user] = [c for c in provider["notificationCases"] if c["user"] == "s1"]
    assert client["notification"]["messages"] == user["messages"] == 1
    assert client["notification"]["count"] == len(set(user["duePoints"])) == 2
    assert client["notification"]["liveDueCount"] == user["openAfterReschedule"] == 1
