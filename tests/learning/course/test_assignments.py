"""真实 SQLite 课程及题版，冻结服务时钟重放提示开启、关闭、延期和提交边界。"""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from learning.course import policy
from learning.course.assignments import point_in_use
from learning.library import create_engine
from learning.providers.embedding import LocalEncoder
from server.assessment.cards import register
from server.context import COOKIE_NAME, ApiError, session_hash, timestamp
from server.main import create_app
from server.review.schedule import parse_instant

EXAMPLES = json.loads((Path(__file__).resolve().parents[3] / "fixtures/m3/assessment.json").read_text())
API = "/api/v1"
LIST = "/courses/course-a/assignments"
T = EXAMPLES["lesson"]
START, INITIAL, EXTENDED_AT, END = (
    parse_instant(T[key]) for key in ("startsAt", "originalDeadline", "extendedAt", "extendedDeadline")
)


def _accounts(db, now):
    tokens = {}
    for actor in ["teacher", "assistant", "one", "two", "other", "admin"]:
        tokens[actor] = uuid4().hex
        db.execute("INSERT INTO learners VALUES(?,?)", (actor, now))
        db.execute(
            """INSERT INTO accounts(id,learner_id,username,display_name,is_admin,qualification,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                actor,
                actor,
                actor,
                actor,
                actor == "admin",
                "APPROVED" if actor == "teacher" else "NONE",
                now,
            ),
        )
        db.execute(
            "INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at) VALUES(?,?,?,?)",
            (session_hash(tokens[actor]), actor, now, END + 30 * 86_400_000),
        )
    for suffix in "ab":
        scope = "course-" + suffix
        db.execute("INSERT INTO scopes VALUES (?,'COURSE')", (scope,))
        db.execute(
            "INSERT INTO courses(id,name,term,teacher_id,created_at) VALUES(?,'课程','冬季','teacher',?)",
            (scope, now),
        )
        for actor, role in [
            ("teacher", "TEACHER"),
            ("assistant", "ASSISTANT"),
            ("one" if suffix == "a" else "other", "STUDENT"),
            ("two", "STUDENT"),
        ]:
            db.execute("INSERT INTO course_members VALUES (?,?,?,?)", (scope, actor, role, now))
        db.execute(
            "INSERT INTO points VALUES (?,?,NULL,'进程调度','概念',1,1)", ("point-" + suffix, scope)
        )
    db.execute("INSERT INTO points VALUES ('extra','course-a',NULL,'内存','概念',1,2)")
    db.execute("INSERT INTO scopes VALUES ('mine','PATH')")
    db.execute(
        "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('mine','one','自学','',1,1)"
    )
    db.execute("INSERT INTO points VALUES ('personal','mine',NULL,'进程调度','概念',1,1)")
    return tokens


def _teacher_card(db, suffix="a", previous=None, **edits):
    version = register(
        db,
        learner_id="teacher",
        scope_id="course-" + suffix,
        point_id="point-" + suffix,
        card=EXAMPLES["versionData"] | edits,
        origin="TEACHER",
        now=START - 10_000,
    )
    db.execute("INSERT INTO bank_versions VALUES (?,?)", (version, previous))
    return version


@pytest.fixture
def lab(tmp_path):
    state = SimpleNamespace(now=START - 1, path=tmp_path / "course.sqlite3")
    engine = create_engine(encoder=LocalEncoder())
    with TestClient(create_app(state.path, engine=engine, clock=lambda: state.now)) as api:
        state.database = api.app.state.services.database
        with state.database.transaction(write=True) as db:
            tokens = _accounts(db, START - 10_000)
            state.version = _teacher_card(db)
            state.other = _teacher_card(db, "b")
            state.choice = _teacher_card(
                db,
                kind="SINGLE",
                stem="请选择正确的队列。",
                options=[
                    {"label": "A", "text": "等待队列"},
                    {"label": "B", "text": "就绪队列"},
                ],
                correctAnswer="B",
                direction="参考答案是Ｂ，对应就绪队列。",
                explanation="解析哨兵：调度器从就绪队列中选择。",
            )

        def request(actor, method, path, **kwargs):
            return api.request(
                method, API + path, headers={"cookie": f"{COOKIE_NAME}={tokens[actor]}"}, **kwargs
            )

        state.request = request

        def call(actor, path, payload=None, status=200):
            res = request(actor, "GET" if payload is None else "POST", path, json=payload)
            assert res.status_code == status, (res.status_code, res.text[:500])
            return res.json()

        state.call = call
        state.payload = {
            "title": "第 1 次练习",
            "startsAt": T["startsAt"],
            "deadline": T["originalDeadline"],
            "cardVersions": [state.version],
        }
        yield state


def publish(lab, **edits):
    return lab.call("teacher", LIST, lab.payload | edits, status=201)


def enter(lab, task, actor="one", version=None, status=201):
    return lab.call(
        actor, f"/assignments/{task}/attempts", {"cardVersion": version or lab.version}, status
    )


def answer(lab, attempt, text="RR", actor="one", status=200):
    return lab.call(actor, "/attempts/submit", {"attemptId": attempt, "answer": text}, status)


def test_deadline_extension_feedback_and_recovery(lab):
    task = publish(lab)["id"]
    path = f"/assignments/{task}"
    assert lab.call("one", path)["cards"] == []
    assert enter(lab, task, status=409)["code"] == "SUBMISSION_CLOSED"
    with lab.database.transaction() as db:
        assert point_in_use(db, "course-a", "point-a", lab.now)
    lab.now = START
    first = enter(lab, task)
    assert first["feedback"] is None and first["card"]["assignmentId"] == task
    attempt = first["card"]["attemptId"]
    assert lab.call("one", path)["canSubmit"]
    assert not lab.call("one", path)["cards"][0]["canExplain"]
    lab.now = parse_instant(EXAMPLES["issuedAt"])
    feedback = answer(lab, attempt)
    assert feedback["direction"] == EXAMPLES["versionData"]["direction"]
    assert feedback["result"] == "incorrect" and feedback["mastery"] == 0
    assert parse_instant(feedback["dueAt"]) == lab.now + 600_000
    assert "correctAnswer" not in feedback and "explanation" not in feedback
    assert enter(lab, task) == {"card": first["card"], "feedback": feedback}
    assert answer(lab, attempt, actor="two", status=403)["code"] == "ACCESS_DENIED"
    assert answer(lab, attempt, "FCFS", status=409)["code"] == "ATTEMPT_CONFLICT"
    second = enter(lab, task, "two")["card"]["attemptId"]
    assert answer(lab, second, "FCFS", "two")["mastery"] == 0.2
    assert lab.call("one", LIST)["items"][0]["answeredCount"] == 1
    lab.now = EXTENDED_AT
    detail = lab.call("teacher", path + "/extend", {"deadline": T["extendedDeadline"]})
    assert detail["extensions"] == [
        {
            "previousDeadline": timestamp(INITIAL),
            "deadline": timestamp(END),
            "changedAt": timestamp(EXTENDED_AT),
        }
    ]
    lab.now = INITIAL
    assert answer(lab, attempt) == feedback
    assert lab.call("one", path)["cards"][0]["feedback"] == feedback
    assert lab.call("one", f"/attempts/{attempt}")["feedback"] == feedback
    retry = lab.call("one", f"/attempts/{attempt}/retry", {}, 201)
    assert retry["parentAttemptId"] == attempt and retry["attemptId"] != attempt
    assert enter(lab, task)["card"] == retry
    assert retry["assignmentId"] == task
    lab.now = END
    assert enter(lab, task, status=409)["code"] == "SUBMISSION_CLOSED"
    assert answer(lab, retry["attemptId"], status=409)["code"] == "SUBMISSION_CLOSED"
    final = lab.call("one", path)
    assert final["status"] == "CLOSED" and not final["canSubmit"]
    assert final["cards"][0]["correctAnswer"] == "FCFS" and final["cards"][0]["feedback"] is None
    assert answer(lab, attempt)["correctAnswer"] == "FCFS"
    assert (
        lab.call("teacher", path + "/extend", {"deadline": timestamp(END + 60000)}, 409)["code"]
        == "ASSIGNMENT_CLOSED"
    )
    with lab.database.transaction() as db:
        assert not point_in_use(db, "course-a", "point-a", lab.now)
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 2
        assert db.execute("SELECT changed_by FROM assignment_extensions").fetchone()[0] == "teacher"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("actor", ["other", "assistant", "admin", "one"])
def test_publish_and_extend_only_by_this_teacher(lab, actor):
    task = publish(lab)["id"]
    path = f"/assignments/{task}"
    assert lab.call(actor, LIST, lab.payload, 403)["code"] == "ACCESS_DENIED"
    assert (
        lab.call(actor, path + "/extend", {"deadline": timestamp(END)}, 403)["code"] == "ACCESS_DENIED"
    )
    if actor != "one":
        assert lab.call(actor, path, status=403)["code"] == "ACCESS_DENIED"
        assert lab.call(actor, LIST, status=403)["code"] == "ACCESS_DENIED"
    lab.now = START
    assert enter(lab, task, "teacher", status=403)["code"] == "ACCESS_DENIED"
    assert enter(lab, task, "one", lab.other, status=403)["code"] == "ACCESS_DENIED"


def test_two_assignments_same_card_do_not_share_explanation(lab):
    restricted = publish(lab)["id"]
    immediate = publish(lab, hintMode=False)["id"]
    lab.now = START
    a, b = [enter(lab, id_)["card"]["attemptId"] for id_ in (restricted, immediate)]
    assert a != b
    assert not lab.call("one", f"/assignments/{immediate}")["cards"][0]["canExplain"]
    assert answer(lab, b)["correctAnswer"] == "FCFS"
    assert "correctAnswer" not in answer(lab, a)
    assert not lab.call("two", f"/assignments/{immediate}")["cards"][0]["canExplain"]
    assert lab.call("one", f"/assignments/{immediate}")["cards"][0]["canExplain"]
    with lab.database.transaction() as db:

        def check(assignment, attempt):
            return policy.authorize(db, "one", "course-a", "point-a", assignment, attempt, lab.now)

        assert check(None, a)["assignmentId"] == restricted
        assert check(None, a)["restricted"] and check(None, None)["restricted"]
        assert check(restricted, None)["restricted"]
        assert not check(immediate, b)["restricted"]
        with pytest.raises(ApiError):
            check(restricted, b)
        with pytest.raises(ApiError):
            policy.authorize(db, "two", "course-a", "point-a", immediate, b, lab.now)
        assert not policy.authorize(db, "one", "mine", "personal", None, None, lab.now)["restricted"]
        assert not policy.authorize(db, "one", "course-a", "extra", None, None, lab.now)["restricted"]
        assert policy.protected_text(db, "one", "course-a", "这道题的ＦＣＦＳ对吗？", lab.now)
        assert not policy.protected_text(
            db, "one", "course-a", "ＦＣＦＳ", lab.now, assignment_id=immediate, attempt_id=b
        )
        assert not policy.protected_text(db, "one", "mine", "ＦＣＦＳ", lab.now)
    new = lab.call("one", f"/attempts/{b}/retry", {}, 201)
    assert not lab.call("one", f"/assignments/{immediate}")["cards"][0]["canExplain"]
    assert answer(lab, new["attemptId"])["correctAnswer"] == "FCFS"


def test_choice_direction_and_gate_after_role_revocation(lab):
    lab.now = START
    task = publish(lab, cardVersions=[lab.choice])["id"]
    card = enter(lab, task, version=lab.choice)["card"]
    assert card["origin"] == "TEACHER" and "correctAnswer" not in card
    feedback = answer(lab, card["attemptId"], "A")
    assert feedback["result"] == "incorrect" and feedback["direction"]
    assert "Ｂ" not in feedback["direction"] and "就绪队列" not in feedback["direction"]
    assert "解析哨兵" not in str(lab.call("one", f"/assignments/{task}"))
    with lab.database.transaction(write=True) as db:
        db.execute("DELETE FROM course_members WHERE learner_id='one'")
    lab.now = END
    answer(lab, card["attemptId"], "A", status=403)
    lab.call("one", f"/attempts/{card['attemptId']}", status=403)
    lab.call("one", f"/assignments/{task}", status=403)


def test_validation_and_failed_extension_roll_back(lab):
    for value in [
        timestamp(START),
        timestamp(START - 5000),
        "2026-12-30T20:00",
        "0001-01-01T00:00:00+01:00",
    ]:
        assert (
            lab.call("teacher", LIST, lab.payload | {"deadline": value}, 422)["code"]
            == "INVALID_DEADLINE"
        )
    assert (
        lab.call("teacher", LIST, lab.payload | {"cardVersions": [lab.version] * 2}, 422)["code"]
        == "INVALID_ASSIGNMENT"
    )
    assert (
        lab.call("teacher", LIST, lab.payload | {"cardVersions": [lab.version, lab.other]}, 403)["code"]
        == "ACCESS_DENIED"
    )
    assert lab.call("teacher", LIST)["items"] == []
    task = publish(lab)["id"]
    path = f"/assignments/{task}"
    assert (
        lab.call("teacher", path + "/extend", {"deadline": timestamp(INITIAL)}, 422)["code"]
        == "INVALID_DEADLINE"
    )
    with lab.database.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER reject_extension_audit BEFORE INSERT ON audit_events
            WHEN NEW.action='ASSIGNMENT_EXTENDED' BEGIN SELECT RAISE(ABORT,'injected'); END""")
    lab.now = EXTENDED_AT
    assert (
        lab.call("teacher", path + "/extend", {"deadline": timestamp(END)}, 503)["code"]
        == "STORAGE_UNAVAILABLE"
    )
    lab.now = INITIAL
    data = lab.call("one", path)
    assert data["extensions"] == [] and data["deadline"] == timestamp(INITIAL)
    assert data["cards"][0]["canExplain"] and not data["canSubmit"]


def test_simultaneous_enter_and_pinned_old_version(lab):
    task = publish(lab)["id"]
    with lab.database.transaction(write=True) as db:
        _teacher_card(db, previous=lab.version, stem="新版本题目")
    lab.now = START
    with ThreadPoolExecutor(max_workers=8) as pool:
        cards = list(pool.map(lambda _: enter(lab, task)["card"], range(12)))
    assert all(card == cards[0] for card in cards)
    assert cards[0]["stem"] == EXAMPLES["versionData"]["stem"]
    with lab.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1


def test_unbound_card_history_and_review_are_rechecked_on_new_publication(lab):
    from server.assessment import issue

    lab.now = START
    with lab.database.transaction(write=True) as db:

        def ai_card(point, stem):
            return issue(
                db,
                learner_id="one",
                scope_id="course-a",
                point_id=point,
                source="TUTOR",
                now=lab.now,
                card={
                    "kind": "SHORT",
                    "stem": stem,
                    "correctAnswer": "示例",
                    "explanation": "受限前的合成反馈",
                },
            )["attemptId"]

        same = ai_card("point-a", "简述调度方式")
        copy = ai_card("extra", "上一课所说的 ＦＣＦＳ 是什么？")
        unrelated = ai_card("extra", "内存分配方式有哪些？")
    feedback = answer(lab, same)
    assert feedback["correctAnswer"] == "示例"
    publish(lab)
    for blocked in (same, copy):
        assert lab.call("one", f"/attempts/{blocked}", status=403)["code"] == "ANSWER_RESTRICTED"
        assert lab.call("one", f"/attempts/{blocked}/retry", {}, 403)["code"] == "ANSWER_RESTRICTED"
    assert answer(lab, same, status=403)["code"] == "ANSWER_RESTRICTED"
    assert answer(lab, copy, status=403)["code"] == "ANSWER_RESTRICTED"
    assert lab.call("one", "/attempts?scopeId=course-a&pointId=point-a")["items"] == []
    assert lab.call("one", f"/attempts/{unrelated}")["card"]["stem"] == "内存分配方式有哪些？"
    lab.now = START + 600_000
    review = lab.call("one", "/reviews")["items"][0]
    assert (
        lab.call("one", f"/reviews/{review['roundId']}/practice", {}, 403)["code"] == "ANSWER_RESTRICTED"
    )
    lab.now = INITIAL
    assert lab.call("one", f"/attempts/{same}")["feedback"] == feedback
    assert lab.call("one", f"/attempts/{copy}")["card"]["stem"].endswith("是什么？")


def test_hint_off_new_retry_is_unanswered_for_unbound_lookup(lab):
    task = publish(lab, hintMode=False)["id"]
    lab.now = START
    attempt = enter(lab, task)["card"]["attemptId"]
    answer(lab, attempt)
    with lab.database.transaction() as db:
        assert not policy.has_restricted(db, "one", "course-a", lab.now)
        assert policy.has_restricted(db, "two", "course-a", lab.now)
    retry = lab.call("one", f"/attempts/{attempt}/retry", {}, 201)
    with lab.database.transaction() as db:
        assert policy.has_restricted(db, "one", "course-a", lab.now)
        assert not policy.authorize(db, "one", "course-a", "point-a", task, attempt, lab.now)[
            "restricted"
        ]
        assert policy.authorize(db, "one", "course-a", "point-a", task, retry["attemptId"], lab.now)[
            "restricted"
        ]
    answer(lab, retry["attemptId"])
    with lab.database.transaction() as db:
        assert not policy.has_restricted(db, "one", "course-a", lab.now)


def test_after_deadline_review_is_independent_and_never_changes_assignment(lab):
    lab.now = START
    task = publish(lab, deadline=timestamp(START + 300_000))["id"]
    first = enter(lab, task)["card"]["attemptId"]
    original = answer(lab, first)
    assert "correctAnswer" not in original
    lab.now = START + 300_000
    frozen = lab.call("one", f"/assignments/{task}")
    assert frozen["cards"][0]["feedback"]["correctAnswer"] == "FCFS"
    assert enter(lab, task, status=409)["code"] == "SUBMISSION_CLOSED"
    assert lab.call("one", f"/attempts/{first}/retry", {}, 409)["code"] == "SUBMISSION_CLOSED"
    assert lab.call("one", "/reviews")["items"] == []
    with lab.database.transaction() as db:
        parent = db.execute("SELECT * FROM attempts WHERE id=?", (first,)).fetchone()
        with pytest.raises(ApiError, match="复习任务"):
            policy.require_review(db, parent, lab.now)
    lab.now = START + 600_000
    [due] = lab.call("one", "/reviews")["items"]
    path = f"/reviews/{due['roundId']}/practice"
    assert lab.call("two", path, {}, 403)["code"] == "ACCESS_DENIED"
    review = lab.call("one", path, {}, 201)
    assert review["source"] == "REVIEW" and review["assignmentId"] == task
    assert review["parentAttemptId"] == first and review["attemptId"] != first
    saved = answer(lab, review["attemptId"], "FCFS")
    assert saved["mastery"] == 0.2 and saved["correctAnswer"] == "FCFS"
    assert answer(lab, review["attemptId"], "FCFS") == saved
    assert lab.call("one", f"/attempts/{review['attemptId']}/retry", {}, 409)["code"] == "REVIEW_NOT_DUE"
    assert lab.call("one", "/reviews")["items"] == []
    assert lab.call("one", f"/assignments/{task}") == frozen | {"serverNow": timestamp(lab.now)}
    with lab.database.transaction() as db:
        row = db.execute(
            "SELECT status,completed_by FROM review_rounds WHERE id=?", (due["roundId"],)
        ).fetchone()
        assert tuple(row) == ("COMPLETED", review["attemptId"])


def test_review_before_extended_deadline_keeps_hint_mode(lab):
    lab.now = START
    task = publish(lab)["id"]
    parent = enter(lab, task)["card"]["attemptId"]
    answer(lab, parent)
    lab.now = EXTENDED_AT
    lab.call("teacher", f"/assignments/{task}/extend", {"deadline": timestamp(END)})
    lab.now = INITIAL
    [due] = lab.call("one", "/reviews")["items"]
    card = lab.call("one", f"/reviews/{due['roundId']}/practice", {}, 201)
    assert card["source"] == "REVIEW" and card["assignmentId"] == task
    saved = answer(lab, card["attemptId"])
    assert not {"correctAnswer", "explanation"}.intersection(saved)
    lab.now = END
    assert answer(lab, card["attemptId"])["correctAnswer"] == "FCFS"


def test_direct_documents_and_search_filter_only_protected_versions(lab):
    course = "/courses/course-a"
    library = lab.call("teacher", course + "/libraries", {"name": "合成讲义"}, 201)["id"]

    def upload(text, previous=None):
        r = lab.request(
            "teacher",
            "POST",
            f"/libraries/{library}/documents",
            files={"file": ("讲义.txt", text.encode("utf-8"), "text/plain")},
            data={"documentId": previous} if previous else {},
        )
        assert r.status_code == 201 and r.json()["status"] == "READY"
        return r.json()

    restricted = upload("讲" * 798 + "ＦＣ\nＦＳ" + "示例" * 90)
    original = f"/versions/{restricted['versionId']}"
    before = lab.call("one", original + "/chunks")["items"]
    assert len(before) == 2
    safe = upload("无关的课程资料。页面置换用于虚拟内存管理。")
    safe_url = f"/versions/{safe['versionId']}"
    task = publish(lab)["id"]
    lab.now = EXTENDED_AT
    lab.call("teacher", f"/assignments/{task}/extend", {"deadline": timestamp(END)})
    lab.now = INITIAL
    for endpoint in ["/original", "/chunks", f"/chunks/{before[0]['chunkId']}"]:
        assert lab.call("one", original + endpoint, status=403)["code"] == "ANSWER_RESTRICTED"
    assert lab.request("teacher", "GET", original + "/original").status_code == 200
    assert "页面置换" in lab.request("one", "GET", safe_url + "/original").text
    query = {"query": "页面置换"}
    hits = lab.call("one", course + "/search", query)["hits"]
    assert hits and {h["versionId"] for h in hits} == {safe["versionId"]}
    assert lab.call("one", course + "/search", {"query": "ＦＣＦＳ"}, 403)["code"] == "ANSWER_RESTRICTED"
    assert lab.call("other", safe_url + "/original", status=403)["code"] == "ACCESS_DENIED"
    newer = upload("操作系统调度入门。", restricted["documentId"])
    assert newer["versionNumber"] == 2
    assert lab.call("one", original + "/original", status=403)["code"] == "ANSWER_RESTRICTED"
    lab.now = END
    assert "ＦＣ" in lab.request("one", "GET", original + "/original").text
    assert lab.call("one", original + f"/chunks/{before[0]['chunkId']}")["historical"]
    with lab.database.transaction(write=True) as db:
        db.execute("DELETE FROM course_members WHERE learner_id='one' AND course_id='course-a'")
    assert lab.call("one", original + "/original", status=403)["code"] == "ACCESS_DENIED"


def test_concurrent_extension_accepts_only_strictly_later_values(lab):
    task = publish(lab)["id"]
    lab.now = EXTENDED_AT
    path = f"/assignments/{task}"

    def extend(value):
        return lab.request("teacher", "POST", path + "/extend", json={"deadline": timestamp(value)})

    with ThreadPoolExecutor(max_workers=4) as pool:
        calls = list(pool.map(extend, [END, END - 60000, END, END]))
    assert all(r.status_code in (200, 422) for r in calls)
    assert sum(r.status_code == 200 and r.json()["deadline"] == timestamp(END) for r in calls) == 1
    details = lab.call("one", path)
    assert details["deadline"] == timestamp(END)
    chain = details["extensions"]
    assert len(chain) == sum(r.status_code == 200 for r in calls)
    assert chain[0]["previousDeadline"] == timestamp(INITIAL) and chain[-1]["deadline"] == timestamp(END)
    assert all(a["deadline"] == b["previousDeadline"] for a, b in pairwise(chain))
    with lab.database.transaction() as db:
        assert db.execute(
            "SELECT count(*) FROM audit_events WHERE action='ASSIGNMENT_EXTENDED'"
        ).fetchone()[0] == len(chain)


def test_open_source_cannot_unlock_different_pending_card_on_same_point(lab):
    lab.now = START
    open_task = publish(lab, hintMode=False)["id"]
    original = enter(lab, open_task)["card"]["attemptId"]
    answer(lab, original)
    publish(lab, cardVersions=[lab.choice])
    with lab.database.transaction() as db:
        key = (db, "one", "course-a", "point-a", open_task, original, lab.now)
        assert policy.authorize(*key)["restricted"]
        assert not policy.authorize(*key, active=False)["restricted"]
    assert lab.call("one", f"/attempts/{original}")["feedback"]["correctAnswer"] == "FCFS"
    assert lab.call("one", f"/assignments/{open_task}")["cards"][0]["canExplain"]


def test_m4_handoff_matches_saved_response_and_course_source(lab):
    sample = json.loads(
        (Path(__file__).resolve().parents[3] / "fixtures/m4/learning-origin.json").read_text()
    )
    lab.now = parse_instant(EXAMPLES["issuedAt"])
    task = publish(lab)["id"]
    card = enter(lab, task)["card"]
    origin = {k: card[k] for k in sample["origin"]}
    aliases = {"assignmentId": task, "cardVersion": lab.version, "attemptId": card["attemptId"]}
    assert origin == sample["origin"] | aliases
    for field in ("scopeId", "pointId", "assignmentId", "cardVersion"):
        assert sample["origin"][field] == T[field]
    assert sample["origin"]["attemptId"] == EXAMPLES["attempts"][0]["attemptId"]
    assert (
        sample["question"]["attemptId"] == sample["origin"]["attemptId"] == sample["submit"]["attemptId"]
    )
    assert sample["confirmation"]["questionId"] == sample["question"]["questionId"]
    assert (
        sample["confirmation"]["mistakeId"]
        == sample["revision"]["mistakeId"]
        == sample["similar"]["mistakeId"]
    )
    assert sample["similar"]["cardVersion"] != sample["origin"]["cardVersion"]
    assert sample["similar"]["assignmentId"] == sample["origin"]["assignmentId"]
    saved = answer(lab, card["attemptId"], sample["submit"]["answer"])
    assert saved == sample["saved"] | {"attemptId": card["attemptId"]}
    lab.now = EXTENDED_AT
    lab.call("teacher", f"/assignments/{task}/extend", {"deadline": timestamp(END)})
    for replay in sample["retries"]:
        lab.now = parse_instant(replay["at"])
        result = answer(lab, card["attemptId"], sample["submit"]["answer"])
        assert ("correctAnswer" in result) == replay["canExplain"]
        assert ("explanation" in result) == replay["canExplain"]
        assert {k: result[k] for k in saved} == saved
    first, last = sample["reportInputs"]
    assert (
        parse_instant(first["endExclusive"])
        <= parse_instant(sample["revision"]["changedAt"])
        < parse_instant(last["endExclusive"])
    )
    assert first["cause"] == sample["revision"]["before"]["cause"] == sample["confirmation"]["cause"]
    assert last["cause"] == sample["revision"]["after"]["cause"]
