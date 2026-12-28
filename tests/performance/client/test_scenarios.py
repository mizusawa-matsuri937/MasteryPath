"""In-process synthetic checks only. No browser, service listener, or load generation."""

import sqlite3
from contextlib import ExitStack, closing

import pytest
from fastapi.testclient import TestClient

from server.main import create_app
from tools.classroom import Account, get, new_user, receive, request
from tools.performance.client.scenarios import PLANS, prepare, verify_database
from tools.rehearsal import submit


def test_formal_sample_sizes():
    assert PLANS["p1"]["p1"] == 30
    for name, online, submitters in (("pilot", 100, 10), ("scale", 300, 30)):
        plan = PLANS[name]
        assert plan["online"] == online
        assert plan["concurrent"] == submitters
        assert plan["rounds"] == 10
    assert all(PLANS[name]["warmup"] == 5 for name in ("p1", "pilot", "scale"))


def test_refuse_existing_database(tmp_path):
    db = tmp_path / "existing.sqlite3"
    db.write_bytes(b"untouched")
    with pytest.raises(FileExistsError):
        prepare(db, PLANS["smoke"])
    assert db.read_bytes() == b"untouched"


def test_synthetic_cohort_and_accounting(tmp_path, monkeypatch):
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    db = tmp_path / "synthetic.sqlite3"
    plan = PLANS["smoke"]
    data = prepare(db, plan)
    with TestClient(create_app(db), base_url="https://testserver") as viewer:
        get(viewer, "/session")
        request(viewer, "POST", "/auth/login", json=data["login"])
        assert len(get(viewer, "/reviews")["items"]) == 1
        history = get(viewer, f"/attempts?scopeId={data['path']}&pointId={data['point']}")
        assert len(history["items"]) == 2
        assert any(not item["feedback"] for item in history["items"])
        request(viewer, "POST", "/auth/logout")
    with ExitStack() as stack, closing(sqlite3.connect(db)) as check:
        users = []
        for student in range(1, plan["online"] + 1):
            user = stack.enter_context(TestClient(create_app(db), base_url="https://testserver"))
            new_user(user, Account(f"perf-{student}", "合成测试"))
            request(
                user, "POST", "/courses/join", json={"code": data["code"], "courseId": data["course"]}
            )
            users.append(user)
        jobs = data["jobs"]
        assert not verify_database(check, plan, jobs)["ok"]
        for i, job in enumerate(jobs):
            for k, user in enumerate(users[: plan["concurrent"]], 1):
                version = get(user, "/assignments/" + job)["cards"][0]["cardVersion"]
                card = receive(user, job, version)["card"]
                answer = "FCFS" if (i + k) % 2 == 0 else "RR"
                first = submit(user, card, answer)
                assert submit(user, card, answer) == first
        audit = verify_database(check, plan, jobs)
        assert audit["ok"]
        assert [r["saved"] for r in audit["rounds"]] == [2, 2]
        assert audit["latestSchedules"] == plan["concurrent"]
        assert not verify_database(check, plan, list(reversed(jobs)))["ok"]
        request(users[-1], "POST", "/auth/logout")
        assert not verify_database(check, plan, jobs)["ok"]
