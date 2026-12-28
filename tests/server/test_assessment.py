from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from server.assessment import issue, pause_card, restore_card
from server.context import ApiError

API = "/api/v1"


def self_card(client, study, stem="调度缩写", correct="FCFS"):
    issued = client.post(
        f"{API}/paths/{study['scope_id']}/cards",
        json={
            "pointId": study["point_id"],
            "kind": "SHORT",
            "stem": stem,
            "correctAnswer": correct,
            "explanation": "验证解析",
        },
    )
    assert issued.status_code == 201, issued.text
    return issued.json()


def send(client, card, answer, status=200):
    response = client.post(
        API + "/attempts/submit", json={"attemptId": card["attemptId"], "answer": answer}
    )
    assert response.status_code == status, response.text
    return response.json()


def another(client, card):
    response = client.post(f"{API}/attempts/{card['attemptId']}/retry")
    assert response.status_code == 201
    return response.json()


def as_millis(iso):
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def test_wrong_answer_exact_due_and_following_days(client, study, clock):
    now = clock.now
    card = self_card(client, study)
    assert card["source"] == "SELF" and card["origin"] == "SELF"
    assert "correctAnswer" not in card and "explanation" not in card
    # 4 次正确（0.80）和 1 次答错（0.70）以真实记录形成前置状态。
    for expected in (0.2, 0.4, 0.6, 0.8):
        assert send(client, card, "FCFS")["mastery"] == expected
        card = another(client, card)
    assert send(client, card, "x")["mastery"] == 0.7
    card = another(client, card)
    wrong = send(client, card, "wrong")
    assert wrong["result"] == "incorrect" and wrong["mastery"] == 0.6
    assert as_millis(wrong["savedAt"]) == now
    assert as_millis(wrong["dueAt"]) == now + 600000
    assert not wrong["mastered"]
    assert wrong["correctAnswer"] == "FCFS" and wrong["explanation"] == "验证解析"
    clock.now += 540000
    assert client.get(API + "/reviews").json() == {"items": []}
    clock.now += 59999
    assert client.get(API + "/reviews").json() == {"items": []}
    clock.now += 1
    [due] = client.get(API + "/reviews").json()["items"]
    assert due["mastery"] == 0.6 and not due["overdue"]
    assert due["pointName"] == "进程调度" and due["scopeName"] == "操作系统"
    exercise = client.post(f"{API}/reviews/{due['roundId']}/practice")
    assert exercise.status_code == 201 and exercise.json()["source"] == "REVIEW"
    assert exercise.json()["parentAttemptId"] == card["attemptId"]
    assert client.get(API + "/reviews").json()["items"] == [due]
    first = send(client, exercise.json(), "FCFS")
    assert first["mastery"] == 0.8 and first["mastered"]
    assert as_millis(first["dueAt"]) == as_millis("2026-12-31T19:10:00+08:00")
    assert client.get(API + "/reviews").json()["items"] == []
    clock.now += 86_400_000
    [tomorrow] = client.get(API + "/reviews").json()["items"]
    assert tomorrow["roundId"] != due["roundId"] and tomorrow["mastery"] == 0.8
    again = client.post(f"{API}/reviews/{tomorrow['roundId']}/practice").json()
    second = send(client, again, "FCFS")
    assert second["mastery"] == 1.0 and second["mastered"]
    assert as_millis(second["dueAt"]) == as_millis("2027-01-06T19:10:00+08:00")
    assert send(client, card, "wrong") == wrong
    assert send(client, card, "FCFS", 409)["code"] == "ATTEMPT_CONFLICT"
    attempts = client.get(
        API + "/attempts", params={"scopeId": study["scope_id"], "pointId": study["point_id"]}
    )
    history = attempts.json()["items"]
    assert len(history) == 8 and history[0]["feedback"] == second and history[2]["feedback"] == wrong
    path = client.get(f"{API}/paths/{study['scope_id']}").json()
    point = path["modules"][0]["points"][0]
    assert point["mastery"] == 1 and point["mastered"] and point["dueAt"] == second["dueAt"]


def test_forbid_forgery_and_cross_learner_access(client, study, clock, factory):
    card = self_card(client, study)
    attempt_id = card["attemptId"]
    for field in (
        "result",
        "mastery",
        "assignmentId",
        "learnerId",
        "scopeId",
        "correctAnswer",
        "dueAt",
        "parentAttemptId",
    ):
        payload = {"attemptId": attempt_id, "answer": "FCFS", field: "forged"}
        assert client.post(API + "/attempts/submit", json=payload).status_code == 422
    for blank in ("", "  ", "\n\t", "\u200b"):
        assert send(client, card, blank, 422)["code"] == "EMPTY_ANSWER"
    assert client.get(f"{API}/attempts/{attempt_id}").json()["feedback"] is None
    with TestClient(factory()) as other:
        other.get(API + "/session")
        assert other.get(f"{API}/attempts/{attempt_id}").status_code == 403
        assert other.post(f"{API}/attempts/{attempt_id}/retry").status_code == 403
        assert send(other, card, "FCFS", 403)["code"] == "ACCESS_DENIED"
    url = f"{API}/paths/{study['scope_id']}"
    path = client.get(url).json()
    body = {k: path[k] for k in ("revision", "topic", "goal", "libraryIds", "modules")}
    point = body["modules"][0]["points"][0]
    assert point["mastery"] is None and point["dueAt"] is None and not point["mastered"]
    point["mastery"] = 1.0
    assert client.put(url, json=body).json()["code"] == "READ_ONLY_PROGRESS"
    assert client.get(url).json()["revision"] == path["revision"]
    assert send(client, card, "FCFS")["mastery"] == 0.2
    with pytest.raises(ApiError), client.app.state.services.database.transaction(write=True) as db:
        issue(
            db,
            **study,
            card={"cardVersion": card["cardVersion"]},
            source="TUTOR",
            now=clock.now,
            parent_attempt_id=attempt_id,
        )


def test_retry_resolves_reviewed_version_without_mutating_history(client, study, clock):
    data = {"kind": "SHORT", "stem": "旧题", "correctAnswer": "x"}
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        original = issue(db, **study, source="TUTOR", now=clock.now, card=data)
        pause_card(db, original["cardVersion"])
    assert send(client, original, "x", 409)["code"] == "CARD_UNAVAILABLE"
    assert client.post(f"{API}/attempts/{original['attemptId']}/retry").status_code == 409
    with store.transaction(write=True) as db:
        new = restore_card(
            db, original["cardVersion"], data | {"stem": "新题", "correctAnswer": "y"}, clock.now
        )
    fresh = another(client, original)
    assert fresh["cardVersion"] == new and fresh["stem"] == "新题"
    assert send(client, fresh, "y")["result"] == "correct"
    old = client.get(f"{API}/attempts/{original['attemptId']}").json()
    assert old["card"]["status"] == "RETIRED" and old["card"]["stem"] == "旧题"
    assert old["feedback"] is None
