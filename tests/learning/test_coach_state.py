"""UC-05 与 UC-04 的契约级测试。存储和约束使用正式 005，成绩输入使用合成事件。"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from learning.coach import state
from learning.tutor import shared

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = json.loads((ROOT / "fixtures/m2/learning.json").read_text())["coach"]


@pytest.fixture
def db(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE learners(id TEXT PRIMARY KEY);
        CREATE TABLE points(scope_id TEXT,id TEXT,PRIMARY KEY(scope_id,id));
        CREATE TABLE attempts(id TEXT PRIMARY KEY, run_id TEXT, learner_id TEXT, scope_id TEXT, point_id TEXT,
              card_version TEXT, source TEXT, assignment_id TEXT, parent_attempt_id TEXT);
        CREATE TABLE card_versions(id TEXT PRIMARY KEY);
        CREATE TABLE chunks(id TEXT PRIMARY KEY);
        CREATE TABLE test_events(attempt TEXT PRIMARY KEY, event TEXT);
        CREATE TABLE coach_outbox(attempt_id TEXT PRIMARY KEY, delivered_at INTEGER);
        INSERT INTO learners VALUES('a'),('b');
        INSERT INTO points VALUES('path-a','point-a'),('path-a','point-b');
        INSERT INTO card_versions VALUES('card-1-v1');
        INSERT INTO chunks VALUES('c1');
    """)
    connection.executescript((ROOT / "learning/migrations/005_coach.sql").read_text())

    def read_event(db, attempt_id):
        event = db.execute("SELECT event FROM test_events WHERE attempt=?", (attempt_id,)).fetchone()
        return json.loads(event[0]) if event else None

    def confirm_event(db, attempt_id, now):
        # 独测读写合成事件。test_coach_flow 在装配树上验证正式签发、提交和回执。
        assert read_event(db, attempt_id) is not None
        db.execute(
            "UPDATE coach_outbox SET delivered_at=? WHERE attempt_id=? AND delivered_at IS NULL",
            (now, attempt_id),
        )

    port = SimpleNamespace(saved_event=read_event, acknowledge=confirm_event)
    monkeypatch.setattr(shared, "assessment", lambda: port)
    yield connection
    connection.close()


def new(db, *, steps=12, owner="a", point="point-a"):
    return state.create(db, owner, "path-a", point, 1798628300000, None, None, None, max_steps=steps)


def quiz(db, run, attempt):
    db.execute(
        "INSERT INTO attempts VALUES(?,?,?,?,?,'card-1-v1','COACH',NULL,NULL)",
        (attempt, run["id"], run["learner_id"], run["scope_id"], run["point_id"]),
    )
    return state.append(
        db,
        run,
        1798628399999,
        "QUIZ",
        "就绪状态",
        card={**SAMPLE["waiting"]["pendingCard"], "attemptId": attempt, "runId": run["id"]},
    )


def event(db, run, attempt, result, mastery):
    value = {
        **SAMPLE["savedEvent"],
        "runId": run["id"],
        "attemptId": attempt,
        "result": result,
        "mastery": mastery,
    }
    db.execute("INSERT INTO test_events VALUES(?,?)", (attempt, json.dumps(value)))
    db.execute("INSERT INTO coach_outbox(attempt_id) VALUES(?)", (attempt,))
    return value


def test_one_active_and_independent_learners(db):
    first = new(db)
    with pytest.raises(sqlite3.IntegrityError):
        new(db)
    waiting = quiz(db, first, "one")
    with pytest.raises(sqlite3.IntegrityError):
        new(db)
    assert new(db, owner="b")["status"] == "RUNNING"
    assert new(db, point="point-b")["status"] == "RUNNING"
    state.finish(db, waiting, "STOPPED", "USER_STOPPED", 1798628400000)
    assert new(db)["id"] != first["id"]


@pytest.mark.parametrize(
    "result,mastery,reason,status,streak",
    [
        ("incorrect", 0.6, "THREE_WRONG", "STOPPED", 3),
        ("incorrect", 0.8, "THREE_WRONG", "STOPPED", 3),
        ("correct", 0.8, "MASTERED", "COMPLETED", 0),
        ("correct", 0.7, "STEP_LIMIT", "COMPLETED", 0),
        ("ungraded", 0.7, "STEP_LIMIT", "COMPLETED", 2),
    ],
)
def test_last_quiz_waits_then_checks_three_wrong_before_target_before_limit(
    db, result, mastery, reason, status, streak
):
    run = new(db)
    for step in SAMPLE["waiting"]["steps"]:
        number = step["number"]
        if step["action"] == "QUIZ":
            attempt = step["card"]["attemptId"]
            run = quiz(db, run, attempt)
            if number == 12:
                break
            observed = event(db, run, attempt, "incorrect" if number != 5 else "correct", 0.7)
            assert state.observe(db, observed)
            run = state.read(db, "a", run["id"])
        else:
            run = state.append(
                db,
                run,
                1798628399999,
                step["action"],
                step["text"],
                review_id={6: "prior-3", 11: "prior-9"}.get(number),
                chunk_id="c1" if step["action"] == "SEARCH" else None,
            )
    assert (
        run["consecutive_wrong"] == 2 and run["status"] == "WAITING_ANSWER" and run["step_count"] == 12
    )
    assert state.check_end(db, run, 1798628400000)["status"] == "WAITING_ANSWER"
    assert state.reconcile(db, run)["status"] == "WAITING_ANSWER"
    final = event(db, run, "attempt-1", result, mastery)
    assert state.observe(db, final)
    assert not state.observe(db, final)
    completed = state.read(db, "a", run["id"])
    assert (completed["reason"], completed["status"], completed["consecutive_wrong"]) == (
        reason,
        status,
        streak,
    )
    assert completed["step_count"] == 12 and completed["ended_at"] == 1798628400000
    with pytest.raises(ValueError):
        state.append(db, completed, 1798628401000, "HINT", "不能出现的第十三步")
    assert len(state.steps(db, completed)) == 12


def test_observation_requires_actual_saved_event_and_matching_ids(db):
    run = quiz(db, new(db), "attempt-1")
    before_commit = {**SAMPLE["savedEvent"], "runId": run["id"]}
    assert not state.observe(db, before_commit)
    db.commit()
    value = event(db, run, "attempt-1", "incorrect", 0.6)
    db.rollback()
    assert not state.observe(db, value)
    saved = event(db, run, "attempt-1", "incorrect", 0.6)
    for key in [
        "learnerId",
        "scopeId",
        "pointId",
        "runId",
        "attemptId",
        "cardVersion",
        "result",
        "mastery",
    ]:
        assert not state.observe(db, {**saved, key: "wrong"})
    db.commit()
    assert state.observe(db, saved)
    db.rollback()  # 模拟回调失败。已判分，教练等待补同步。
    assert state.reconcile(db, run)["consecutive_wrong"] == 1
    assert not state.observe(db, saved)
    assert state.steps(db, run)[0]["result"] == "incorrect"
    assert db.execute("SELECT count(*) FROM test_events").fetchone()[0] == 1


def test_late_results_do_not_wake_another_run(db):
    old = quiz(db, new(db), "prior")
    state.finish(db, old, "STOPPED", "USER_STOPPED", 1798628400000)
    latest = quiz(db, new(db), "current")
    assert not state.observe(db, event(db, old, "prior", "correct", 0.8))
    assert state.reconcile(db, latest)["status"] == "WAITING_ANSWER"
    assert state.steps(db, latest)[0]["result"] is None
    assert state.read(db, "a", old["id"])["reason"] == "USER_STOPPED"


@pytest.mark.parametrize("stop", ["point", "reported"])
def test_external_invalidation_is_scoped_and_atomic(db, stop):
    pending = quiz(db, new(db), "first")
    other = new(db, point="point-b")
    db.commit()
    if stop == "point":
        state.deactivate(db, "path-a", "point-a", 1798628400000)
    else:
        state.invalidate_card(db, "card-1-v1", 1798628400000)
    updated = state.read(db, "a", pending["id"])
    assert updated["status"] == "FAILED"
    assert updated["reason"] == ("POINT_INACTIVE" if stop == "point" else "INVALID_CARD")
    assert state.read(db, "a", other["id"])["status"] == "RUNNING"
    db.rollback()
    assert state.read(db, "a", pending["id"])["status"] == "WAITING_ANSWER"


def test_report_after_grading_preserves_authoritative_observation(db):
    run = quiz(db, new(db), "ok")
    event(db, run, "ok", "correct", 0.8)
    state.invalidate_card(db, "card-1-v1", 1798628400001)
    assert state.read(db, "a", run["id"])["reason"] == "MASTERED"
    assert (
        db.execute("SELECT delivered_at FROM coach_outbox WHERE attempt_id='ok'").fetchone()[0]
        == 1798628400001
    )
    assert state.steps(db, run)[0]["observed_at"] == 1798628400000


def test_wrong_owner_or_reissued_card_cannot_be_a_quiz(db):
    first, second = new(db), new(db, owner="b")
    with pytest.raises(sqlite3.IntegrityError, match="invalid coach attempt"):
        db.execute(
            "INSERT INTO attempts VALUES('unauthorized',?,'b','path-a','point-a','card-1-v1','COACH',NULL,NULL)",
            (first["id"],),
        )
    quiz(db, first, "first")
    with pytest.raises(sqlite3.IntegrityError, match="invalid coach step"):
        state.append(
            db,
            second,
            1798628400000,
            "QUIZ",
            "他人题卡",
            card={"attemptId": "first", "cardVersion": "card-1-v1"},
        )
    state.finish(db, first, "STOPPED", "USER_STOPPED", 1798628400001)
    db.execute(
        "INSERT INTO attempts VALUES('later',?,'a','path-a','point-a','card-1-v1','COACH',NULL,'first')",
        (first["id"],),
    )
    with pytest.raises(sqlite3.IntegrityError, match="invalid coach attempt"):
        db.execute(
            "INSERT INTO attempts VALUES('new',?,'a','path-a','point-a','card-1-v1','COACH',NULL,NULL)",
            (first["id"],),
        )
    with pytest.raises(sqlite3.IntegrityError, match="invalid coach step"):
        state.append(
            db,
            new(db),
            1798628400002,
            "QUIZ",
            "旧题重练",
            card={"attemptId": "later", "cardVersion": "card-1-v1"},
        )
