"""复习排期的历史反算、人工改期与到期边界。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from server.assessment import access, issue, pause_card, restore_card
from server.review.schedule import DAY, MINUTE, counts, plan

from .test_assessment import API, another, as_millis, self_card, send
from .test_identity import call, login, register


def test_factor_floor_half_up_interval_cap_and_no_time_decay():
    state = None
    for i, interval in enumerate([1, 6, 17, 49, 147, 365, 365]):
        step = plan(state, "correct", 0, 0.8)
        assert step.interval_days == interval and step.due_at == interval * DAY
        assert step.factor == 260 + 10 * i and step.consecutive_success == i + 1
        assert step.mastery == min(100, (i + 1) * 20)
        state = asdict(step)
    assert (
        plan(
            {"mastery": 50, "factor": 140, "consecutive_success": 2, "interval_days": 3},
            "correct",
            0,
            0.8,
        ).interval_days
        == 5
    )
    for i in range(12):
        failed = plan(state, "incorrect", DAY, 0.8)
        assert failed.consecutive_success == failed.interval_days == 0
        assert failed.mastery == max(0, 90 - i * 10)
        assert failed.factor >= 130 and failed.due_at == DAY + 10 * MINUTE
        state = asdict(failed)
    assert failed.factor == 130
    assert plan(state, "correct", DAY, 0.8).interval_days == 1
    with pytest.raises(ValueError):
        plan(state, "ungraded", DAY, 0.8)


def current(client, study):
    row = client.get(f"{API}/paths/{study['scope_id']}").json()
    return row["modules"][0]["points"][0]


def reschedule(client, round_id, stamp, status=200):
    response = client.post(f"{API}/reviews/{round_id}/reschedule", json={"dueAt": stamp})
    assert response.status_code == status, response.text
    return response.json()


def open_question(client, study, clock):
    with client.app.state.services.database.transaction(write=True) as db:
        return issue(
            db,
            **study,
            source="TUTOR",
            now=clock.now,
            card={"kind": "OPEN", "stem": "分析", "correctAnswer": "参考答案"},
        )


@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("early_change", (0, 0)),
        ("late_change", (0, 1)),
        ("open_only", (0, 1)),
        ("failed", (0, 1)),
        ("completed_and_replayed", (1, 1)),
        ("late_change_and_early_grade", (1, 1)),
        ("replace_early", (0, 0)),
        ("inactive_after_due", (0, 1)),
        ("inactive_before_due", (0, 0)),
    ],
)
def test_period_reconstruction_without_opening_the_list(client, study, clock, scenario, expected):
    now = clock.now
    store = client.app.state.services.database
    card = self_card(client, study)
    original = send(client, card, "x")
    assert as_millis(original["dueAt"]) == now + 10 * MINUTE
    round_id = current(client, study)["roundId"]
    clock.now += (
        9 * MINUTE
        if scenario in ("early_change", "replace_early", "inactive_before_due")
        else 15 * MINUTE
    )
    if "change" in scenario:
        moved = reschedule(client, round_id, "2026-12-31T16:00:00+08:00")
        assert moved["roundId"] == round_id and not moved["overdue"]
        clock.now += MINUTE
    if scenario == "open_only":
        answer = send(client, open_question(client, study, clock), "我的看法")
        assert answer["result"] == "ungraded" and answer["correctAnswer"] == "参考答案"
        assert answer["mastery"] == 0 and answer["dueAt"] == original["dueAt"]
    if scenario == "failed":
        with store.transaction(write=True) as db:
            db.execute("""CREATE TRIGGER break_grade AFTER INSERT ON review_rounds
                          BEGIN SELECT RAISE(ABORT,'rollback'); END""")
        assert send(client, another(client, card), "FCFS", 503)["code"] == "STORAGE_UNAVAILABLE"
    if scenario in ("completed_and_replayed", "late_change_and_early_grade", "replace_early"):
        extra = another(client, card)
        first = send(client, extra, "FCFS")
        assert send(client, extra, "FCFS") == send(client, extra, "FCFS") == first
    if "inactive" in scenario:
        url = f"{API}/paths/{study['scope_id']}"
        data = client.get(url).json()
        data["modules"][0]["points"][0]["active"] = False
        payload = {key: data[key] for key in ("topic", "goal", "libraryIds", "modules", "revision")}
        assert client.put(url, json=payload).status_code == 200
        point = current(client, study)
        assert point["mastery"] == 0 and point["dueAt"] is None and point["roundId"] is None
        assert send(client, card, "x") == original
        assert client.post(f"{API}/attempts/{card['attemptId']}/retry").status_code == 409
    midnight = as_millis("2026-12-31T00:00:00+08:00")
    with store.transaction() as db:
        result = counts(
            db, study["learner_id"], study["scope_id"], midnight - DAY, midnight, now=clock.now
        )
        assert (result["completed"], result["due"]) == expected
        if "change" in scenario:
            [change] = db.execute("SELECT * FROM review_reschedules").fetchall()
            assert (
                change["old_due_at"] == now + 10 * MINUTE and change["changed_at"] == clock.now - MINUTE
            )
            assert change["new_due_at"] == as_millis("2026-12-31T16:00:00+08:00")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_open_only_has_no_progress_and_keeps_due_until_valid_grade(client, study, clock):
    answer = send(client, open_question(client, study, clock), "一段思考")
    assert answer["result"] == "ungraded" and answer["mastery"] is None
    assert not answer["mastered"] and answer["dueAt"] is None
    with client.app.state.services.database.transaction() as db:
        for table in ("progress", "review_rounds"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    first = self_card(client, study)
    send(client, first, "wrong")
    clock.now += 10 * MINUTE
    [due] = client.get(API + "/reviews").json()["items"]
    send(client, open_question(client, study, clock), "继续思考")
    assert client.get(API + "/reviews").json()["items"] == [due]
    repeated = another(client, first)
    second = send(client, repeated, "wrong")
    assert as_millis(second["dueAt"]) == clock.now + 10 * MINUTE
    assert client.get(API + "/reviews").json()["items"] == []
    with client.app.state.services.database.transaction() as db:
        completed = counts(
            db, study["learner_id"], study["scope_id"], clock.now - 1, clock.now + 1, now=clock.now
        )
        assert completed == {"completed": 1, "due": 1}


def test_two_sessions_resume_one_unanswered_review_but_manual_retry_is_new(
    client, study, clock, factory
):
    credentials, _ = register(client)
    call(client, "/auth/claim", json={"confirm": True})
    send(client, self_card(client, study), "RR")
    clock.now += 10 * MINUTE
    [due] = client.get(API + "/reviews").json()["items"]
    path = f"/reviews/{due['roundId']}/practice"
    with TestClient(factory()) as phone, TestClient(factory()) as other:
        login(phone, credentials)
        register(other, "other-learner")
        gate = Barrier(2)

        def enter(device):
            gate.wait(timeout=8)
            return call(device, path, 201)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(enter, [client, phone])
        assert first == second
        clock.now += MINUTE
        assert call(phone, path, 201) == first
        assert call(other, path, 403)["code"] == "ACCESS_DENIED"
        postponed = "2026-12-30T19:20:00+08:00"
        reschedule(client, due["roundId"], postponed)
        assert call(phone, path, 409)["code"] == "REVIEW_NOT_DUE"
        clock.now = as_millis(postponed)
        assert call(phone, path, 201) == first
        saved = send(phone, first, "FCFS")
        assert send(client, second, "FCFS") == saved and saved["mastery"] == 0.2
        assert send(client, second, "RR", 409)["code"] == "ATTEMPT_CONFLICT"
        assert client.post(API + path).status_code == 403
        clock.now += DAY
        [next_due] = client.get(API + "/reviews").json()["items"]
        again = another(client, first)
        next_path = f"/reviews/{next_due['roundId']}/practice"
        resumed = call(phone, next_path, 201)
        assert resumed["attemptId"] not in (again["attemptId"], first["attemptId"])
        assert resumed["parentAttemptId"] == first["attemptId"]
        assert call(client, next_path, 201) == resumed


def test_pending_review_rechecks_reported_and_replaced_version(client, study, clock):
    db = client.app.state.services.database
    card = {"kind": "SHORT", "stem": "旧题", "correctAnswer": "FCFS"}
    with db.transaction(write=True) as conn:
        original = issue(conn, **study, source="TUTOR", now=clock.now, card=card)
    send(client, original, "RR")
    clock.now += 10 * MINUTE
    [due] = client.get(API + "/reviews").json()["items"]
    path = f"/reviews/{due['roundId']}/practice"
    old = call(client, path, 201)
    with db.transaction(write=True) as conn:
        pause_card(conn, original["cardVersion"])
    assert call(client, path, 409)["code"] == "CARD_UNAVAILABLE"
    with db.transaction(write=True) as conn:
        version = restore_card(conn, original["cardVersion"], card | {"stem": "修订题"}, clock.now)
    new = call(client, path, 201)
    assert new["attemptId"] != old["attemptId"] and new["cardVersion"] == version
    assert call(client, path, 201) == new


def test_after_midnight_overdue_does_not_advance_automatically(client, study, clock):
    answer = send(client, self_card(client, study), "x")
    clock.now = as_millis("2026-12-30T23:59:59.999+08:00")
    [due] = client.get(API + "/reviews").json()["items"]
    assert not due["overdue"]
    clock.now += 1
    assert client.get(API + "/reviews").json()["items"] == [due | {"overdue": True}]
    assert current(client, study)["dueAt"] == answer["dueAt"]
    retry = client.post(f"{API}/reviews/{due['roundId']}/practice").json()
    send(client, retry, "FCFS")
    with client.app.state.services.database.transaction() as db:
        yesterday = counts(
            db, study["learner_id"], study["scope_id"], clock.now - DAY, clock.now, now=clock.now
        )
        assert yesterday == {"due": 1, "completed": 0}


def test_invalid_or_failed_reschedule_preserves_plan(client, study, clock, factory):
    send(client, self_card(client, study), "x")
    initial = current(client, study)
    rid = initial["roundId"]
    assert client.post(f"{API}/reviews/{rid}/practice").status_code == 409
    for bad in (
        "2026-12-30T19:00:00+08:00",
        "2026-12-29T19:00:00+08:00",
        "2026-12-31T19:00:00",
        "9999-12-31T23:59:59.999-12:00",
        "0001-01-01T00:00:00+08:00",
        "invalid",
    ):
        assert reschedule(client, rid, bad, 422)["code"] == "INVALID_DUE_AT"
    with TestClient(factory()) as other:
        other.get(API + "/session")
        assert reschedule(other, rid, "2026-12-31T19:00:00+08:00", 403)["code"] == "ACCESS_DENIED"
        assert other.post(f"{API}/reviews/{rid}/practice").status_code == 403
        assert other.get(API + "/reviews").json()["items"] == []
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER fail_reschedule AFTER UPDATE ON review_rounds
                      BEGIN SELECT RAISE(ABORT,'failure'); END""")
    assert reschedule(client, rid, "2026-12-31T19:00:00+08:00", 503)["code"] == "STORAGE_UNAVAILABLE"
    assert current(client, study) == initial
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM review_reschedules").fetchone()[0] == 0


def test_multiple_points_sorted_and_requires_new_threshold_only_on_next_grade(
    client, study, clock, monkeypatch
):
    path = client.get(f"{API}/paths/{study['scope_id']}").json()
    second = study | {"point_id": path["modules"][0]["points"][1]["id"]}
    first = self_card(client, study)
    early = send(client, first, "FCFS")
    assert not early["mastered"] and early["mastery"] == 0.2
    monkeypatch.setattr(access, "threshold", lambda _: 0.2)
    later = send(client, self_card(client, second), "x")
    assert not current(client, study)["mastered"]
    clock.now += DAY
    items = client.get(API + "/reviews").json()["items"]
    assert [entry["dueAt"] for entry in items] == [later["dueAt"], early["dueAt"]]
    assert send(client, another(client, first), "FCFS")["mastered"]
    assert send(client, first, "FCFS") == early
    assert current(client, study)["mastered"]


def test_day_to_date_includes_due_now_but_not_future_plans(client, study, clock):
    send(client, self_card(client, study), "x")
    with client.app.state.services.database.transaction() as db:
        args = (db, study["learner_id"], study["scope_id"], clock.now - 1, clock.now + DAY)
        assert counts(*args, now=clock.now + 10 * MINUTE - 1) == {"due": 0, "completed": 0}
        assert counts(*args, now=clock.now + 10 * MINUTE) == {"due": 1, "completed": 0}


def test_reschedule_preserves_utc_milliseconds_without_float_rounding(client, study):
    send(client, self_card(client, study), "x")
    rid = current(client, study)["roundId"]
    moved = reschedule(client, rid, "9999-12-31T23:59:59.999Z")
    assert moved["dueAt"] == "9999-12-31T23:59:59.999+00:00"
    assert current(client, study)["dueAt"] == moved["dueAt"]
