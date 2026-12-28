import json

from .fixture_db import ROOT


def test_handoff_map_stream_and_pending_last_step():
    data = json.loads((ROOT / "fixtures/m2/learning.json").read_text(encoding="utf-8"))
    assert data["version"] == "0.3"
    modules = data["map"]["response"]["modules"]
    assert 3 <= len(modules) <= 6
    for module in modules:
        assert module["title"] and 2 <= len(module["points"]) <= 5
        for point in module["points"]:
            assert point["type"] in {"流程", "记忆", "设计", "概念"} and point["name"]
    stream = data["tutor"]["events"]
    assert [e["event"] for e in stream] == ["start", "delta", "citation", "card", "done"]
    assert stream[2]["data"]["versionId"] == data["tutor"]["historical"]["versionId"] == "v1"
    assert stream[2]["data"]["page"] == 8
    assert not set(stream[3]["data"]["card"]).intersection({"correctAnswer", "explanation"})
    coach = data["coach"]
    run = coach["waiting"]
    assert run["status"] == "WAITING_ANSWER" and run["consecutiveWrong"] == 2
    assert len(run["steps"]) == run["stepCount"] == run["maxSteps"] == 12
    assert run["steps"][-1]["card"] == run["pendingCard"]
    for key in ["runId", "cardVersion", "scopeId", "pointId", "attemptId"]:
        assert run["pendingCard"][key] == coach["savedEvent"][key]
    assert coach["savedEvent"]["result"] == "incorrect"
    assert coach["afterObservation"] == {
        "status": "STOPPED",
        "reason": "THREE_WRONG",
        "stepCount": 12,
        "consecutiveWrong": 3,
    }
