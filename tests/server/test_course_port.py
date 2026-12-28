"""M3 交接。以独立测试策略代替课程权限，题卡、进度和排期走真实存储与提交。"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from server.assessment import access, issue
from server.assessment.cards import register
from server.context import denied
from server.review import progress
from server.review.schedule import counts

from .test_assessment import API, another, as_millis, send

SAMPLE = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures/m3/assessment.json").read_text(encoding="utf-8")
)


def test_course_port_isolates_shared_question_and_rechecks_current_deadline(
    client, factory, clock, monkeypatch
):
    store = client.app.state.services.database
    lesson = SAMPLE["lesson"]
    other = SAMPLE["sameVersionOtherAssignment"]
    scope, point = lesson["scopeId"], lesson["pointId"]
    deadline = as_millis(lesson["originalDeadline"])
    clock.now = as_millis(SAMPLE["issuedAt"])
    errors = SAMPLE["errors"]

    with TestClient(factory()) as second:
        users = {"s1": client, "s2": second}
        learners = {k: v.get(API + "/session").json()["learnerId"] for k, v in users.items()}
        assert learners["s1"] != learners["s2"]
        members = {
            learners[a["id"]] for a in SAMPLE["actors"] if a.get("canPractice") and a["scopeId"] == scope
        }

        def require_scope(db, learner_id, scope_id, *, student=False):
            if scope_id != scope or learner_id not in members:
                raise denied()
            return "COURSE"

        def policy(db, binding, now):
            require_scope(db, binding["learner_id"], binding["scope_id"])
            if binding["card_version"] != version or binding["point_id"] != point:
                raise denied()
            assignment = binding["assignment_id"]
            if assignment not in (lesson["assignmentId"], other["assignmentId"]):
                raise denied()
            saved = db.execute("SELECT 1 FROM answers WHERE attempt_id=?", (binding["id"],)).fetchone()
            return access.Visibility(
                as_millis(lesson["startsAt"]) <= now < deadline,
                now >= deadline or (assignment == other["assignmentId"] and bool(saved)),
            )

        monkeypatch.setattr(access, "require_scope", require_scope)
        monkeypatch.setattr(access, "visibility", policy)
        with store.transaction(write=True) as db:
            db.execute("INSERT INTO learners VALUES ('t1',?)", (clock.now,))
            db.execute("INSERT INTO scopes VALUES (?,'COURSE')", (scope,))
            db.execute(
                "INSERT INTO points VALUES (?,?,NULL,?,'概念',1,1)", (point, scope, lesson["pointName"])
            )
            version = register(
                db,
                learner_id="t1",
                scope_id=scope,
                point_id=point,
                origin="TEACHER",
                now=clock.now,
                card=SAMPLE["versionData"],
            )

            def assign(actor, assignment):
                return issue(
                    db,
                    learner_id=learners[actor],
                    scope_id=scope,
                    point_id=point,
                    source="ASSIGNMENT",
                    assignment_id=assignment,
                    card={"cardVersion": version},
                    now=clock.now,
                )

            one, two = (assign(k, lesson["assignmentId"]) for k in users)
            immediate = assign("s1", other["assignmentId"])
        assert one["cardVersion"] == two["cardVersion"] == immediate["cardVersion"]
        assert one["attemptId"] != two["attemptId"] and "correctAnswer" not in immediate
        for card, case in zip((one, two), SAMPLE["attempts"], strict=True):
            result = send(users[case["actor"]], card, case["answer"])
            assert (result["result"], result["mastery"]) == (case["result"], case["mastery"])
            assert as_millis(result["dueAt"]) == as_millis(case["dueAt"])
            assert not {"correctAnswer", "explanation"}.intersection(result)
            assert result["direction"] == SAMPLE["versionData"]["direction"]
        with store.transaction() as db:
            a, b = (progress(db, u, scope, point) for u in learners.values())
            assert a["roundId"] != b["roundId"] and a["mastery"] == 0 and b["mastery"] == 0.2
            assert as_millis(a["dueAt"]) < as_millis(b["dueAt"])
            for i, u in enumerate(learners.values()):
                assert counts(db, u, scope, clock.now, deadline, now=clock.now + 600000)["due"] == 1 - i
        wrong = errors["wrongOwner"]
        assert send(second, one, "RR", wrong["status"])["code"] == wrong["code"]
        conflict = errors["changedAnswer"]
        assert send(client, one, "FCFS", conflict["status"])["code"] == conflict["code"]
        assert send(client, immediate, "RR")["correctAnswer"] == "FCFS"
        assert "correctAnswer" not in send(client, one, "RR")
        clock.now = as_millis(lesson["extendedAt"])
        assert clock.now < deadline
        original_deadline = deadline
        deadline = as_millis(lesson["extendedDeadline"])
        clock.now = original_deadline
        assert "correctAnswer" not in send(client, one, "RR")
        extra = another(client, one)
        assert extra["assignmentId"] == lesson["assignmentId"]
        clock.now = deadline
        assert send(client, one, "RR")["correctAnswer"] == "FCFS"
        closed = errors["firstSubmitAtDeadline"]
        assert send(client, extra, "RR", closed["status"])["code"] == closed["code"]
        members.remove(learners["s1"])
        assert send(client, one, "RR", 403)["code"] == "ACCESS_DENIED"
        assert client.get(f"{API}/attempts/{one['attemptId']}").status_code == 403
        assert send(second, two, "FCFS")["mastery"] == 0.2
        with store.transaction() as db:
            assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 3
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
