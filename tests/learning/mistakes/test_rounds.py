"""UC-04 同连接写入。合成课程和确认稿，题版、签发、判分和排期均使用实际实现。"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from learning.mistakes.records import first_round, record_revision
from server.assessment import issue
from tests.learning.course.test_assignments import START, _teacher_card, answer


def setup(state):
    state.now = START
    with state.database.transaction(write=True) as db:
        db.execute(
            """INSERT INTO mistakes(id,learner_id,scope_id,point_id,stem,answer,source,confirmed_at,updated_at)
            VALUES('m','one','course-a','point-a','合成题干','RR','MANUAL',?,?)""",
            (START, START),
        )
        first_round(db, "m", START)
        record_revision(db, "m")
        item = issue(
            db,
            learner_id="one",
            scope_id="course-a",
            point_id="point-a",
            source="SIMILAR",
            mistake_id="m",
            now=START,
            card={"cardVersion": state.version},
        )
    return item["attemptId"]


def snapshot(state):
    with state.database.transaction() as db:
        return [
            list(map(tuple, db.execute(f"SELECT * FROM {table} ORDER BY rowid")))
            for table in ("answers", "progress", "review_rounds", "mistake_rounds")
        ]


def current(state):
    with state.database.transaction() as db:
        [row] = db.execute(
            "SELECT round,understood_count,ordinal FROM mistake_rounds WHERE status='ACTIVE'"
        )
        return tuple(row)


@pytest.mark.parametrize("table", ["answers", "progress", "review_rounds", "mistake_rounds"])
def test_same_transaction_on_storage_failure(lab, table):
    attempt = setup(lab)
    before = snapshot(lab)
    with lab.database.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER stop_write BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT, 'fail'); END"
        )
    assert answer(lab, attempt, "FCFS", status=503)["code"] == "STORAGE_UNAVAILABLE"
    assert snapshot(lab) == before
    with lab.database.transaction(write=True) as db:
        db.execute("DROP TRIGGER stop_write")
    assert answer(lab, attempt, "FCFS")["mastery"] == 0.2
    assert current(lab) == (2, 1, 2)


def test_simultaneous_delivery_retry_and_open_questions(lab):
    attempt = setup(lab)
    with ThreadPoolExecutor(max_workers=4) as pool:
        saved = list(pool.map(lambda _: answer(lab, attempt, "FCFS"), range(8)))
    assert all(s == saved[0] for s in saved)
    assert current(lab) == (2, 1, 2)
    assert answer(lab, attempt, "X", status=409)["code"] == "ATTEMPT_CONFLICT"
    retry = lab.call("one", f"/attempts/{attempt}/retry", {}, 201)
    assert retry["mistakeId"] == "m" and retry["attemptId"] != attempt
    assert answer(lab, retry["attemptId"], "X")["mastery"] == 0.1
    assert current(lab) == (1, 1, 3)
    before = snapshot(lab)
    with lab.database.transaction(write=True) as db:
        version = _teacher_card(db, kind="OPEN", correctAnswer=None)
        card = issue(
            db,
            learner_id="one",
            scope_id="course-a",
            point_id="point-a",
            source="SIMILAR",
            mistake_id="m",
            now=START,
            card={"cardVersion": version},
        )
    assert answer(lab, card["attemptId"], "开放作答")["result"] == "ungraded"
    after = snapshot(lab)
    assert len(after[0]) == len(before[0]) + 1 and after[1:] == before[1:]
    assert current(lab) == (1, 1, 3)


@pytest.mark.parametrize(
    "table,operation",
    [
        ("answers", "INSERT"),
        ("progress", "INSERT"),
        ("progress", "UPDATE"),
        ("review_rounds", "INSERT"),
        ("review_rounds", "UPDATE"),
        ("mistake_rounds", "UPDATE"),
        ("mistake_rounds", "INSERT"),
    ],
)
def test_ignored_write_cannot_acknowledge_a_partial_grade(lab, table, operation):
    first = setup(lab)
    answer(lab, first, "FCFS")
    attempt = lab.call("one", f"/attempts/{first}/retry", {}, 201)["attemptId"]
    before = snapshot(lab)
    with lab.database.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER ignore_write BEFORE {operation} ON {table} BEGIN SELECT RAISE(IGNORE); END"
        )
    assert answer(lab, attempt, "X", status=503)["code"] == "STORAGE_UNAVAILABLE"
    assert snapshot(lab) == before
    with lab.database.transaction(write=True) as db:
        db.execute("DROP TRIGGER ignore_write")
    assert answer(lab, attempt, "X")["mastery"] == 0.1
    assert current(lab) == (1, 1, 3)


@pytest.mark.parametrize(
    "table,operation,action",
    [
        ("mistakes", "INSERT", "create"),
        ("mistake_revisions", "INSERT", "create"),
        ("mistake_rounds", "INSERT", "create"),
        ("mistake_revisions", "INSERT", "revise"),
        ("mistakes", "UPDATE", "revise"),
        ("mistakes", "UPDATE", "remove"),
        ("mistake_rounds", "UPDATE", "remove"),
        ("attempts", "INSERT", "practice"),
    ],
)
def test_silent_failure_in_draft_or_confirmation_reverts_changes(book, table, operation, action):
    path = "/mistakes"
    if action != "create":
        item = book.call("one", path, book.draft, 201)
        path += "/" + item["mistakeId"]
    with book.database.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER skip_write BEFORE {operation} ON {table} BEGIN SELECT RAISE(IGNORE); END"
        )
    if action == "create":
        book.call("one", path, book.draft, 503)
        assert book.call("one", path) == {"items": []}
        with book.database.transaction() as db:
            for name in ("mistakes", "mistake_revisions", "mistake_rounds"):
                assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == 0
        return
    if action == "revise":
        book.call(
            "one",
            path,
            {"revision": 1, "pointId": "extra", "stem": "改稿", "answer": "改答", "cause": None},
            503,
            method="PUT",
        )
    elif action == "remove":
        book.call("one", path, method="DELETE", status=503)
    else:
        book.call("one", path + "/similar", {"count": 1}, 503)
    assert book.call("one", path) == item


@pytest.mark.parametrize(
    "table,operation", [("review_reschedules", "INSERT"), ("review_rounds", "UPDATE")]
)
def test_ignored_reschedule_preserves_due_and_history(lab, table, operation):
    first = setup(lab)
    answer(lab, first, "X")
    lab.now += 600_000
    [due] = lab.call("one", "/reviews")["items"]
    with lab.database.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER skip_write BEFORE {operation} ON {table} BEGIN SELECT RAISE(IGNORE); END"
        )
    result = lab.call(
        "one", f"/reviews/{due['roundId']}/reschedule", {"dueAt": "2026-12-31T19:00:00+08:00"}, 503
    )
    assert result["code"] == "STORAGE_UNAVAILABLE"
    assert lab.call("one", "/reviews")["items"] == [due]
    with lab.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM review_reschedules").fetchone()[0] == 0
