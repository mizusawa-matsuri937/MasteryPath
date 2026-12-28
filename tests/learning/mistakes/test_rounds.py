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
