from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from server.assessment import access, acknowledge, issue, saved_event
from server.context import ApiError

from .test_assessment import API, another, self_card, send


@pytest.mark.parametrize("same_answer", [False, True])
def test_parallel_same_attempt_and_different_answers(client, study, clock, same_answer):
    card = self_card(client, study)
    barrier = Barrier(30)

    def submit(i):
        barrier.wait(timeout=20)
        return client.post(
            API + "/attempts/submit",
            json={
                "attemptId": card["attemptId"],
                "answer": "FCFS" if same_answer or i < 15 else "not FCFS",
            },
        )

    with ThreadPoolExecutor(max_workers=30) as pool:
        results = list(pool.map(submit, range(30)))
    successes = [response.json() for response in results if response.status_code == 200]
    failures = [response.json() for response in results if response.status_code == 409]
    if same_answer:
        assert len(successes) == 30 and not failures
    else:
        assert len(successes) == len(failures) == 15
    assert all(item == successes[0] for item in successes)
    assert all(item["code"] == "ATTEMPT_CONFLICT" for item in failures)
    with client.app.state.services.database.transaction() as db:
        assert [
            db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("answers", "progress", "review_rounds")
        ] == [1, 1, 1]
    clock.now += 4 * 86_400_000
    assert send(client, card, successes[0]["answer"]) == successes[0]


def test_independent_parallel_attempts_follow_saved_sequence(client, study):
    cards = [self_card(client, study) for _ in range(12)]
    barrier = Barrier(len(cards))

    def submit(pair):
        i, card = pair
        barrier.wait(timeout=10)
        return send(client, card, "FCFS" if i % 3 else "x")

    with ThreadPoolExecutor(max_workers=len(cards)) as pool:
        feedback = list(pool.map(submit, enumerate(cards)))
    assert len({f["savedAt"] for f in feedback}) == 1
    state = 0
    with client.app.state.services.database.transaction() as db:
        rows = db.execute("SELECT * FROM answers ORDER BY sequence").fetchall()
        assert len(rows) == len(cards)
        for row in rows:
            state = min(100, max(0, state + (20 if row["answer"] == "FCFS" else -10)))
            assert row["mastery"] == state
        assert db.execute("SELECT mastery FROM progress").fetchone()[0] == state
        assert (
            db.execute("SELECT count(*) FROM review_rounds WHERE status='SCHEDULED'").fetchone()[0] == 1
        )
        assert (
            db.execute("SELECT count(*) FROM review_rounds WHERE status='REPLACED'").fetchone()[0] == 11
        )


def test_committed_feedback_lost_and_recovered_after_restart(client, study, clock, factory):
    card = self_card(client, study)
    original = send(client, card, "wrong")
    clock.now += 10 * 60_000
    other = another(client, card)
    assert send(client, other, "FCFS")["mastery"] == 0.2
    cookies = dict(client.cookies)
    with TestClient(factory()) as restarted:
        restarted.cookies.update(cookies)
        retrieved = restarted.get(f"{API}/attempts/{card['attemptId']}").json()
        assert retrieved == {"card": card, "feedback": original}
        assert send(restarted, card, "wrong") == original
        assert send(restarted, card, "different", 409)["code"] == "ATTEMPT_CONFLICT"
        with restarted.app.state.services.database.transaction() as db:
            assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 2
            assert db.execute("SELECT count(*) FROM review_rounds").fetchone()[0] == 2
            assert db.execute("SELECT mastery FROM progress").fetchone()[0] == 20


def _snapshot(db):
    return {
        table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for table in (
            "answers",
            "progress",
            "review_rounds",
            "review_reschedules",
            "mistake_fixture",
            "coach_outbox",
        )
    }


@pytest.mark.parametrize(
    "failed_table,action",
    [
        ("answers", "INSERT"),
        ("progress", "UPDATE"),
        ("review_rounds", "UPDATE"),
        ("review_rounds", "INSERT"),
        ("mistake_fixture", "UPDATE"),
        ("coach_outbox", "INSERT"),
    ],
)
def test_all_writes_or_none(client, study, clock, monkeypatch, failed_table, action):
    # 用同事务的受控错题端口验证组合回滚，实际错题业务在 M4 验证。
    monkeypatch.setattr(access, "visibility", lambda *a: access.Visibility(True, True))

    def mistake(db, binding, result, now):
        db.execute(
            "UPDATE mistake_fixture SET round=CASE WHEN ?='correct' THEN round+1 ELSE 1 END WHERE id=?",
            (result, binding["mistake_id"]),
        )

    monkeypatch.setattr(access, "update_mistake", mistake)
    store = client.app.state.services.database
    card = self_card(client, study)
    for expected in (0.2, 0.4, 0.6, 0.8):
        assert send(client, card, "FCFS")["mastery"] == expected
        card = another(client, card)
    assert send(client, card, "x")["mastery"] == 0.7
    clock.now += 600_000
    with store.transaction(write=True) as db:
        db.execute("CREATE TABLE mistake_fixture(id TEXT PRIMARY KEY, round INTEGER)")
        db.execute("INSERT INTO mistake_fixture VALUES('m',4)")
        quiz = issue(
            db,
            **study,
            source="COACH",
            run_id="run",
            mistake_id="m",
            now=clock.now,
            card={"kind": "SHORT", "stem": "验证", "correctAnswer": "a"},
        )
        state = _snapshot(db)
        db.execute(f"""CREATE TRIGGER fail_after_write AFTER {action} ON {failed_table}
                       BEGIN SELECT RAISE(ABORT,'synthetic rollback'); END""")
    assert send(client, quiz, "b", 503)["code"] == "STORAGE_UNAVAILABLE"
    with store.transaction(write=True) as db:
        assert _snapshot(db) == state
        db.execute("DROP TRIGGER fail_after_write")
    assert send(client, quiz, "b")["mastery"] == 0.6
    with store.transaction() as db:
        assert db.execute("SELECT round FROM mistake_fixture").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 6
        assert (
            db.execute("SELECT count(*) FROM review_rounds WHERE status='COMPLETED'").fetchone()[0] == 1
        )
        assert db.execute("SELECT count(*) FROM coach_outbox").fetchone()[0] == 1


def test_observer_retry_is_separate_from_first_commit(client, study, factory, clock):
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        db.execute("CREATE TABLE observed(id TEXT PRIMARY KEY)")
        quiz = issue(
            db,
            **study,
            source="COACH",
            run_id="waiting",
            now=clock.now,
            card={"kind": "SHORT", "stem": "测试", "correctAnswer": "value"},
        )
    cookies = dict(client.cookies)
    calls = []

    def observer(db, event):
        # 使用另一连接确认：教练观察前判分已经提交。
        with store.transaction() as check:
            assert saved_event(check, event["attemptId"]) == event
        db.execute("INSERT INTO observed VALUES(?)", (event["attemptId"],))
        calls.append(event)
        if len(calls) == 1:
            raise RuntimeError("simulated observer failure")

    with TestClient(factory(observe=observer)) as session:
        session.cookies.update(cookies)
        first = send(session, quiz, "value")
        assert first["mastery"] == 0.2
        with store.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM observed").fetchone()[0] == 0
            assert db.execute("SELECT delivered_at FROM coach_outbox").fetchone()[0] is None
    clock.now += 10
    with TestClient(factory(observe=observer)) as session:
        session.cookies.update(cookies)
        assert send(session, quiz, "value") == send(session, quiz, "value") == first
        replay = another(session, quiz)
        assert "parentAttemptId" not in quiz and replay["parentAttemptId"] == quiz["attemptId"]
        assert replay["source"] == "COACH" and replay["runId"] == quiz["runId"]
        assert send(session, replay, "value")["mastery"] == 0.4
        history = session.get(
            f"{API}/attempts", params={"scopeId": study["scope_id"], "pointId": study["point_id"]}
        ).json()["items"]
        assert [a["card"] for a in history] == [replay, quiz]
        assert session.get(f"{API}/attempts/{replay['attemptId']}").json()["card"] == replay
    assert len(calls) == 2 and calls[0] == calls[1]
    with store.transaction(write=True) as db:
        assert db.execute("SELECT count(*) FROM observed").fetchone()[0] == 1
        assert saved_event(db, replay["attemptId"]) is None
        acknowledge(db, quiz["attemptId"], clock.now + 1)
        assert db.execute("SELECT delivered_at FROM coach_outbox").fetchone()[0] == clock.now
        assert db.execute("SELECT COUNT(*) FROM answers").fetchone()[0] == 2


def test_binding_retains_assignment_after_extension(client, study, clock, monkeypatch):
    # 按作业最新有效时间重算授权。M2 只验证组合入口，真实教师发布与延期属于 M3。
    origin = clock.now
    deadline = origin + 600_000
    store = client.app.state.services.database

    def policy(db, binding, now):
        assert binding["assignment_id"] == "assignment"
        return access.Visibility(now < deadline, now >= deadline)

    monkeypatch.setattr(access, "visibility", policy)
    with store.transaction(write=True) as db:
        assignment = issue(
            db,
            **study,
            source="TUTOR",
            assignment_id="assignment",
            now=clock.now,
            card={
                "kind": "SHORT",
                "stem": "课程题",
                "correctAnswer": "受限答案",
                "explanation": "完整解析",
                "direction": "先确认题意",
            },
        )
    feedback = send(client, assignment, "wrong")
    assert not {"correctAnswer", "explanation"}.intersection(feedback)
    deadline += 86_400_000
    clock.now = origin + 600_000
    assert send(client, assignment, "wrong") == feedback
    extended = another(client, assignment)
    assert extended["assignmentId"] == "assignment"
    [due] = client.get(API + "/reviews").json()["items"]
    retry = client.post(f"{API}/reviews/{due['roundId']}/practice")
    assert retry.status_code == 201 and retry.json()["assignmentId"] == "assignment"
    with pytest.raises(ApiError), store.transaction(write=True) as db:
        issue(
            db,
            **study,
            source="REVIEW",
            parent_attempt_id=assignment["attemptId"],
            now=clock.now,
            card={"cardVersion": assignment["cardVersion"]},
        )
    clock.now = deadline
    assert send(client, assignment, "wrong")["explanation"] == "完整解析"
    assert client.post(f"{API}/attempts/{assignment['attemptId']}/retry").status_code == 409
    assert client.post(f"{API}/reviews/{due['roundId']}/practice").status_code == 409
    assert send(client, extended, "wrong", 409)["code"] == "SUBMISSION_CLOSED"
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 1
