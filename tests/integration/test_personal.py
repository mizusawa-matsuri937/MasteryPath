"""Replay T-REV across public APIs. Starting progress is earned through real, graded answers."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from server.main import create_app

from .test_space import api, start


@dataclass
class Clock:
    time: datetime

    def __call__(self):
        return int(self.time.timestamp() * 1000)


EVENING = datetime.fromisoformat("2026-12-30T19:00:00+08:00")
CORRECT = "Round Robin"


def build_path(c, name="进程调度"):
    path = api(c, "POST", "/paths", 201, json={"topic": "操作系统", "goal": "轮转", "libraryIds": []})
    body = {
        "topic": path["topic"],
        "goal": path["goal"],
        "libraryIds": [],
        "revision": 1,
        "modules": [{"title": "调度方法", "points": [{"name": name, "type": "概念", "active": True}]}],
    }
    updated = api(c, "PUT", "/paths/" + path["id"], json=body)
    return updated["id"], updated["modules"][0]["points"][0]["id"]


def self_card(c, scope, point):
    result = api(
        c,
        "POST",
        f"/paths/{scope}/cards",
        201,
        json={
            "pointId": point,
            "kind": "SHORT",
            "stem": "请写出轮转调度的英文全称。",
            "correctAnswer": CORRECT,
            "explanation": "多个就绪进程轮流使用时间片。",
        },
    )
    assert result["pointId"] == point and result["source"] == "SELF"
    assert {"correctAnswer", "explanation", "learnerId"}.isdisjoint(result)
    return result["attemptId"]


def retry(c, attempt):
    new = api(c, "POST", f"/attempts/{attempt}/retry", 201)
    assert new["attemptId"] != attempt
    return new["attemptId"]


def submit(c, attempt, answer, status=200):
    return api(c, "POST", "/attempts/submit", status, json={"attemptId": attempt, "answer": answer})


def due(c):
    return api(c, "GET", "/reviews")["items"]


def same_time(value, expected):
    observed = datetime.fromisoformat(value)
    assert observed.tzinfo is not None and observed == expected


def count_rows(dbfile):
    with sqlite3.connect(dbfile) as conn:
        return tuple(
            conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("answers", "progress", "review_rounds")
        )


@pytest.fixture
def simulated_day(tmp_path, monkeypatch):
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    return tmp_path / "learner.sqlite3", Clock(EVENING - timedelta(hours=1))


def test_end_to_end_replay_and_review(simulated_day):
    dbfile, clock = simulated_day
    with (
        TestClient(create_app(dbfile, clock=clock)) as c,
        TestClient(create_app(dbfile, clock=clock)) as other,
    ):
        assert start(c) != start(other)
        scope, point = build_path(c)
        first = self_card(c, scope, point)
        api(other, "GET", f"/attempts/{first}", 403)
        submit(other, first, CORRECT, 403)
        assert submit(c, first, " \t\n ", 422)["code"] == "EMPTY_ANSWER"
        api(
            c,
            "POST",
            "/attempts/submit",
            422,
            json={"attemptId": first, "answer": CORRECT, "result": "correct"},
        )
        assert count_rows(dbfile) == (0, 0, 0)
        current = first
        for i, expected in enumerate((0.2, 0.4, 0.6, 0.8, 0.7)):
            if i:
                current = retry(c, current)
            result = submit(c, current, "  Round    Robin\n" if i < 4 else "FCFS")
            assert result["mastery"] == pytest.approx(expected)
            assert result["mastered"] == (i == 3)
        clock.time = EVENING
        attempt = retry(c, current)
        before = count_rows(dbfile)
        assert before == (5, 1, 5)
        simultaneous = Barrier(10)

        def send(_):
            simultaneous.wait(timeout=10)
            return submit(c, attempt, "FCFS")

        with ThreadPoolExecutor(max_workers=10) as workers:
            responses = list(workers.map(send, range(10)))
        recorded = responses[0]
        assert all(item == recorded for item in responses)
        assert recorded["result"] == "incorrect"
        assert recorded["mastery"] == pytest.approx(0.6)
        same_time(recorded["savedAt"], EVENING)
        same_time(recorded["dueAt"], EVENING + timedelta(minutes=10))
        assert count_rows(dbfile) == (6, 1, 6)
        assert submit(c, attempt, CORRECT, 409)["code"] == "ATTEMPT_CONFLICT"
        assert due(other) == []
        clock.time = EVENING + timedelta(minutes=9, seconds=59, milliseconds=999)
        assert due(c) == []
        clock.time = EVENING + timedelta(minutes=10)
        tasks = due(c)
        assert len(tasks) == 1 and tasks[0]["pointId"] == point and not tasks[0]["overdue"]
        assert tasks[0]["mastery"] == pytest.approx(0.6)
        api(other, "POST", f"/reviews/{tasks[0]['roundId']}/practice", 403)
        review = api(c, "POST", f"/reviews/{tasks[0]['roundId']}/practice", 201)
        assert review["attemptId"] != attempt
        assert due(c) == tasks
        good = submit(c, review["attemptId"], CORRECT)
        assert good["mastery"] == pytest.approx(0.8) and good["mastered"]
        tomorrow = EVENING + timedelta(days=1, minutes=10)
        same_time(good["dueAt"], tomorrow)
        assert due(c) == []
        cookies = dict(c.cookies)
    with TestClient(create_app(dbfile, clock=clock)) as restored:
        restored.cookies.update(cookies)
        clock.time = tomorrow
        assert len(due(restored)) == 1
        assert submit(restored, attempt, "FCFS") == recorded
        feedback = api(restored, "GET", f"/attempts/{attempt}")["feedback"]
        assert feedback == recorded
        second = retry(restored, review["attemptId"])
        again = submit(restored, second, CORRECT)
        assert again["mastery"] == pytest.approx(1.0)
        same_time(again["dueAt"], tomorrow + timedelta(days=6))
        assert count_rows(dbfile) == (8, 1, 8)
        assert len(api(restored, "GET", f"/attempts?scopeId={scope}&pointId={point}")["items"]) == 8
        assert due(restored) == []


def test_failed_second_grade_rolls_back_every_write_and_can_be_retried(simulated_day):
    dbfile, clock = simulated_day
    with TestClient(create_app(dbfile, clock=clock)) as c:
        start(c)
        scope, point = build_path(c)
        initial = self_card(c, scope, point)
        submit(c, initial, "FIFO")
        repeat = retry(c, initial)
        clock.time = EVENING
        before = due(c)
        assert len(before) == 1
        assert count_rows(dbfile) == (1, 1, 1)
        with sqlite3.connect(dbfile) as db:
            db.execute("""CREATE TRIGGER fail_new_round BEFORE INSERT ON review_rounds
                          BEGIN SELECT RAISE(ABORT,'Injected review failure'); END""")
        assert submit(c, repeat, CORRECT, 503)["code"] == "STORAGE_UNAVAILABLE"
        assert due(c) == before
        assert api(c, "GET", f"/attempts/{repeat}")["feedback"] is None
        assert count_rows(dbfile) == (1, 1, 1)
        with sqlite3.connect(dbfile) as db:
            db.execute("DROP TRIGGER fail_new_round")
        retry_time = clock.time = EVENING + timedelta(minutes=1)
        retry_feedback = submit(c, repeat, CORRECT)
        same_time(retry_feedback["savedAt"], retry_time)
        same_time(retry_feedback["dueAt"], retry_time + timedelta(days=1))
        assert count_rows(dbfile) == (2, 1, 2)
        assert due(c) == []


@pytest.mark.parametrize("move_by,expected_due", [(9, False), (10, True), (15, True)])
def test_reschedule_preserves_the_actual_due_even_when_nobody_read_the_list(
    simulated_day, move_by, expected_due
):
    dbfile, clock = simulated_day
    with TestClient(create_app(dbfile, clock=clock)) as c:
        start(c)
        scope, point = build_path(c)
        first = self_card(c, scope, point)
        clock.time = EVENING
        submit(c, first, "FCFS")
        path = api(c, "GET", f"/paths/{scope}")
        round_id = path["modules"][0]["points"][0]["roundId"]
        future = EVENING + timedelta(days=1)
        clock.time = EVENING + timedelta(minutes=move_by)
        url = f"/reviews/{round_id}/reschedule"
        api(c, "POST", url, 422, json={"dueAt": clock.time.isoformat()})
        rescheduled = api(c, "POST", url, json={"dueAt": future.isoformat()})
        same_time(rescheduled["dueAt"], future)
        assert rescheduled["roundId"] == round_id
        assert due(c) == []
        clock.time += timedelta(minutes=3)
        second = retry(c, first)
        submit(c, second, "FCFS")
        with sqlite3.connect(dbfile) as db:
            result = db.execute(
                "SELECT first_due_at,completed_by,completed_at FROM review_rounds WHERE id=?",
                (round_id,),
            ).fetchone()
            assert result == (
                (int((EVENING + timedelta(minutes=10)).timestamp() * 1000), second, clock())
                if expected_due
                else (None, None, None)
            )
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_deactivation_withdraws_overdue_but_preserves_the_learner_record(simulated_day):
    dbfile, clock = simulated_day
    with TestClient(create_app(dbfile, clock=clock)) as c:
        start(c)
        scope, point = build_path(c)
        first = self_card(c, scope, point)
        clock.time = EVENING
        feedback = submit(c, first, "FCFS")
        clock.time = EVENING + timedelta(hours=5)
        tasks = due(c)
        assert len(tasks) == 1 and tasks[0]["overdue"]
        url = f"/paths/{scope}"
        path = api(c, "GET", url)
        module = path["modules"][0]
        updated = {
            "revision": path["revision"],
            "goal": path["goal"],
            "topic": path["topic"],
            "libraryIds": [],
            "modules": [
                {
                    "id": module["id"],
                    "title": module["title"],
                    "points": [{"id": point, "type": "概念", "name": "进程调度", "active": False}],
                }
            ],
        }
        result = api(c, "PUT", url, json=updated)
        assert result["status"] == "DRAFT"
        assert due(c) == []
        assert api(c, "GET", f"/attempts/{first}")["feedback"] == feedback
        with sqlite3.connect(dbfile) as db:
            record = db.execute(
                "SELECT first_due_at,completed_by,status FROM review_rounds WHERE id=?",
                (tasks[0]["roundId"],),
            ).fetchone()
        assert record[0] == int((EVENING + timedelta(minutes=10)).timestamp() * 1000)
        assert record[1] is None and record[2] != "SCHEDULED"
