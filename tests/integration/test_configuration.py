"""Table 2-2 effective times with real public requests and immutable historical records."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from server.main import create_app
from tools.classroom import Account, create_admin, get, login, new_user, request

from .test_personal import CORRECT, EVENING, Clock, build_path, retry, self_card, submit
from .test_space import api, upload


@pytest.fixture
def signed_in(tmp_path, monkeypatch):
    for env in ("MP_EMBED_BASE_URL", "MP_LLM_BASE_URL", "MP_LLM_MODEL", "MP_LLM_MODELS"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    db = tmp_path / "working.sqlite3"
    operator = Account("operator", "配置管理员")
    account = Account("registered", "学习者")
    create_admin(db, operator)
    clock = Clock(EVENING)
    with (
        TestClient(create_app(db, clock=clock)) as admin,
        TestClient(create_app(db, clock=clock)) as learner,
    ):
        login(admin, operator)
        new_user(learner, account)
        yield admin, learner, account, db, clock


def change(admin, config, expected=200, **values):
    return request(
        admin,
        "PUT",
        "/admin/settings",
        expected,
        json={
            "revision": config["revision"],
            "values": {**config["values"], **values},
            "reason": "验证下一次生效规则",
        },
    )


def test_failure_cycle_preserves_lock_duration_and_new_settings(signed_in):
    admin, learner, account, db, clock = signed_in
    old = get(admin, "/admin/settings")
    assert old["values"]["loginAttempts"] == 5 and old["values"]["lockMinutes"] == 15
    anon = Account(account.username, account.display_name)
    with TestClient(create_app(db, clock=clock)) as second:
        get(second, "/session")

        def attempt(who, code):
            return request(second, "POST", "/auth/login", code, json=who.login())

        assert attempt(anon, 401)["code"] == "INVALID_CREDENTIALS"
        change(learner, old, 403, loginAttempts=2)
        update = change(admin, old, loginAttempts=2, lockMinutes=1)
        assert update["revision"] == old["revision"] + 1
        change(admin, old, 409, lockMinutes=2)
        for _ in range(3):
            attempt(anon, 401)
        assert attempt(anon, 423)["code"] == "ACCOUNT_LOCKED"
        clock.time += timedelta(minutes=14, seconds=59)
        attempt(account, 423)
        clock.time += timedelta(seconds=1)
        assert attempt(account, 200)["account"]["username"] == account.username
        attempt(anon, 401)
        attempt(anon, 423)
        clock.time += timedelta(minutes=1)
        attempt(account, 200)


def test_new_grade_new_run_and_new_index_apply_settings_at_distinct_times(signed_in):
    admin, student, _, db, _clock = signed_in
    old = get(admin, "/admin/settings")
    scope, point = build_path(student)
    args = {"scopeId": scope, "pointId": point}
    run = api(student, "POST", "/coach/runs", json=args)
    assert (run["target"], run["maxSteps"]) == (0.8, 12)
    attempt = self_card(student, scope, point)
    initial = submit(student, attempt, CORRECT)
    assert initial["mastery"] == 0.2 and not initial["mastered"]
    lib = api(student, "POST", "/libraries", 201, json={"name": "分段变化"})["id"]
    text = ("Scheduling gives runnable tasks access to the processor. " * 18).encode()
    first = upload(student, lib, "old.txt", text, "text/plain")
    change(admin, old, 422, chunkSize=100, chunkOverlap=100)
    change(admin, old, 422, model="not-an-available-deployment")
    assert get(admin, "/admin/settings") == old
    active = change(admin, old, masteryThreshold=0.2, coachSteps=3, chunkSize=100, chunkOverlap=20)
    assert active["values"]["coachSteps"] == 3
    assert submit(student, attempt, CORRECT) == initial
    saved = get(student, "/coach/runs/" + run["runId"])
    assert (saved["target"], saved["maxSteps"]) == (0.8, 12)
    api(student, "POST", "/coach/runs/" + run["runId"] + "/stop")
    another, another_point = build_path(student, "独立知识点")
    fresh = api(student, "POST", "/coach/runs", json={"scopeId": another, "pointId": another_point})
    assert (fresh["target"], fresh["maxSteps"]) == (0.2, 3)
    latest = submit(student, retry(student, attempt), CORRECT)
    assert latest["mastery"] == 0.4 and latest["mastered"]
    assert get(student, "/attempts/" + attempt)["feedback"] == initial
    second = upload(student, lib, "new.txt", text, "text/plain")
    with sqlite3.connect(db) as conn:

        def longest(row):
            return conn.execute(
                "SELECT MAX(length(text)) FROM chunks WHERE version_id=?", (row["versionId"],)
            ).fetchone()[0]

        assert 100 < longest(first) <= 800
        assert 0 < longest(second) <= 100
        assert conn.execute(
            "SELECT count(*) FROM audit_events WHERE action='SETTINGS_CHANGED'"
        ).fetchone() == (1,)
    restored = change(admin, active, **old["defaults"])
    assert restored["values"] == old["defaults"]
    assert get(student, "/attempts/" + latest["attemptId"])["feedback"] == latest
    assert get(student, "/coach/runs/" + fresh["runId"])["target"] == 0.2
