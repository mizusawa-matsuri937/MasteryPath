"""人工确认、来源复验、错因修订及撤销走课程 HTTP 与持久化服务。"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from server.context import timestamp
from tests.learning.course.test_assignments import END, EXTENDED_AT, INITIAL, answer, enter, publish

BASE = "/mistakes"


def save(book, **edits):
    return book.call("one", BASE, book.draft | edits, 201)


@pytest.mark.parametrize("table", ["mistakes", "mistake_revisions", "mistake_rounds"])
def test_rollback_on_any_confirmation_failure(book, table):
    with book.database.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER stop_write BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'failure'); END"
        )
    assert book.call("one", BASE, book.draft, 503)["code"] == "STORAGE_UNAVAILABLE"
    with book.database.transaction(write=True) as db:
        for name in ("mistakes", "mistake_revisions", "mistake_rounds"):
            assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == 0
        db.execute("DROP TRIGGER stop_write")
    assert save(book)["round"] == 1


def test_confirm_retry_update_and_acl(book):
    with ThreadPoolExecutor(max_workers=4) as pool:
        items = list(pool.map(lambda _: save(book), range(6)))
    assert all(i == items[0] for i in items)
    first = items[0]
    key = BASE + "/" + first["mistakeId"]
    assert first["source"] == "MANUAL" and first["cause"] is None and not first["restricted"]
    assert len(first["history"]) == 1 and first["understoodCount"] == 0 and first["canPractice"]
    assert book.call("one", BASE + "?cause=NONE")["items"][0]["mistakeId"] == first["mistakeId"]
    assert book.call("one", BASE, book.draft | {"stem": "冲突"}, 409)["code"] == "CONFIRM_CONFLICT"
    assert book.call("two", BASE)["items"] == []
    for actor in ("teacher", "assistant", "admin", "two", "other"):
        assert book.call(actor, key, status=403)["code"] == "ACCESS_DENIED"
        assert book.call(actor, key, status=403, method="DELETE")["code"] == "ACCESS_DENIED"
    for actor in ("teacher", "assistant", "admin", "other"):
        book.call(actor, BASE, book.draft, 403)
    book.call("one", BASE, book.draft | {"assignmentId": "spoof"}, 422)
    book.call("one", BASE, book.draft | {"answer": " "}, 422)
    edit = {
        "revision": 1,
        "stem": "学生改过的题干",
        "answer": "重新复述",
        "cause": "方法不会",
        "pointId": "extra",
    }
    later = book.call("one", key, edit, method="PUT")
    assert [v["cause"] for v in later["history"]] == ["方法不会", None]
    assert later["revision"] == 2 and later["history"][1]["stem"] == first["stem"]
    assert book.call("one", key, edit, 409, method="PUT")["code"] == "REVISION_CONFLICT"
    assert (
        book.call("one", BASE + "?scopeId=course-a&pointId=extra&cause=方法不会")["items"][0][
            "pointName"
        ]
        == "内存"
    )
    assert book.call("one", BASE + "?cause=NONE")["items"] == []
    assert save(book) == later


def test_original_question_and_assignment_survive_extension_and_edit(book):
    task = publish(book)["id"]
    attempt = enter(book, task)["card"]["attemptId"]
    url = f"/mistakes/source?scopeId=course-a&attemptId={attempt}"
    assert book.call("one", url, status=409)["code"] == "ANSWER_REQUIRED"
    answer(book, attempt)
    draft = book.call("one", url)
    assert draft["restricted"] and draft["assignmentId"] == task and draft["answer"] == "RR"
    assert "FCFS" not in str(draft)
    book.call("two", url, status=403)
    with book.database.transaction(write=True) as db:
        db.execute(
            """INSERT INTO tutor_questions
        (id,learner_id,scope_id,point_id,topic,question,version,created_at,assignment_id,context_attempt_id)
        VALUES('q','one','course-a','point-a','调度','请说明解题思路',1,?,?,?)""",
            (book.now, task, attempt),
        )
    origin = book.call("one", BASE + "/source?scopeId=course-a&questionId=q")
    assert origin["stem"] == "请说明解题思路" and origin["answer"] == "RR" and origin["restricted"]
    assert origin["attemptId"] == attempt and origin["assignmentId"] == task
    original = save(book, questionId="q", stem=origin["stem"], answer=origin["answer"])
    assert original["source"] == "QUESTION" and original["assignmentId"] == task
    key = BASE + "/" + original["mistakeId"]
    similar = book.call("one", key + "/similar", {"count": 2}, 201)
    [variant] = similar["items"]
    assert variant["origin"] == "TEACHER" and variant["assignmentId"] == task
    assert variant["cardVersion"] == book.alternative and variant["mistakeId"] == original["mistakeId"]
    book.now = EXTENDED_AT
    book.call("teacher", f"/assignments/{task}/extend", {"deadline": timestamp(END)})
    book.now = INITIAL
    reply = answer(book, variant["attemptId"], "X")
    assert "correctAnswer" not in reply and "explanation" not in reply
    assert book.call("one", key)["attempts"][0]["feedback"] == reply
    changed = book.call(
        "one",
        key,
        {"revision": 1, "stem": "人工确认", "answer": "RR", "cause": "计算失误", "pointId": "extra"},
        method="PUT",
    )
    assert changed["assignmentId"] == task and changed["restricted"]
    book.now = END
    assert not book.call("one", key)["restricted"]
    assert answer(book, variant["attemptId"], "X")["correctAnswer"] == "RR"


def test_delete_cancels_practice_only(book):
    initial = save(book)
    key = BASE + "/" + initial["mistakeId"]
    variants = book.call("one", key + "/similar", {"count": 2}, 201)["items"]
    assert len(variants) == 2
    first, second = [v["attemptId"] for v in variants]
    saved = answer(book, first, "X")
    with book.database.transaction() as db:
        before = tuple(db.execute("SELECT * FROM review_rounds").fetchone())
    book.call("one", key, status=204, method="DELETE")
    book.call("one", key, status=403)
    assert book.call("one", BASE)["items"] == []
    assert answer(book, first, "X") == saved
    assert answer(book, second, "X", status=409)["code"] == "MISTAKE_DELETED"
    assert book.call("one", key + "/similar", {"count": 1}, 409)["code"] == "MISTAKE_DELETED"
    with book.database.transaction() as db:
        assert tuple(db.execute("SELECT * FROM review_rounds").fetchone()) == before
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM mistake_revisions").fetchone()[0] == 1
        assert (
            db.execute("SELECT count(*) FROM mistake_rounds WHERE status='CANCELLED'").fetchone()[0] == 1
        )
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_old_variant_rechecks_issued_point_after_multiple_reclassifications(book):
    task = publish(book)["id"]
    item = save(book, pointId="extra")
    path = BASE + "/" + item["mistakeId"]

    def change(point, revision):
        return book.call(
            "one",
            path,
            {
                "pointId": point,
                "revision": revision,
                "stem": book.draft["stem"],
                "answer": "自填答案",
                "cause": "审题不清",
            },
            method="PUT",
        )

    assert change("point-a", 1)["restricted"]
    [card] = book.call("one", path + "/similar", {"count": 1}, 201)["items"]
    assert card["pointId"] == "point-a" and card["cardVersion"] == book.alternative
    first = answer(book, card["attemptId"], "X")
    assert "correctAnswer" not in first and "explanation" not in first
    book.now = EXTENDED_AT
    book.call("teacher", f"/assignments/{task}/extend", {"deadline": timestamp(END)})
    book.now = INITIAL
    changed = change("extra", 2)
    assert changed["attempts"][0]["feedback"] == first
    assert answer(book, card["attemptId"], "X") == first
    book.now = END
    assert answer(book, card["attemptId"], "X")["correctAnswer"] == "RR"


@pytest.mark.parametrize("prior", [True, False])
def test_deleted_practice_never_reopens_via_personal_due_list(book, prior):
    from server.assessment import issue

    if prior:
        with book.database.transaction(write=True) as db:
            ordinary = issue(
                db,
                learner_id="one",
                scope_id="course-a",
                point_id="point-a",
                source="TUTOR",
                card={"kind": "SHORT", "stem": "独立旧题", "correctAnswer": "有效"},
                now=book.now,
            )
        answer(book, ordinary["attemptId"], "错")
    item = save(book)
    path = BASE + "/" + item["mistakeId"]
    [variant] = book.call("one", path + "/similar", {"count": 1}, 201)["items"]
    answer(book, variant["attemptId"], "X")
    book.call("one", path, status=204, method="DELETE")
    book.now += 600_000
    [round_] = book.call("one", "/reviews")["items"]
    practice = f"/reviews/{round_['roundId']}/practice"
    if prior:
        card = book.call("one", practice, {}, 201)
        assert card["source"] == "REVIEW" and "mistakeId" not in card and card["stem"] == "独立旧题"
        assert card["parentAttemptId"] == ordinary["attemptId"]
        answer(book, card["attemptId"], "有效")
        assert not book.call("one", "/reviews")["items"]
    else:
        result = book.call("one", practice, {}, 409)
        assert result["code"] == "CARD_UNAVAILABLE" and "可判分题" in result["message"]
        assert book.call("one", "/reviews")["items"] == [round_]
    with book.database.transaction() as db:
        assert not db.execute("SELECT 1 FROM mistake_rounds WHERE status='ACTIVE'").fetchall()


def test_m5_teacher_variant_replay_matches_handoff_and_preserves_single_grade(book):
    import json
    from pathlib import Path

    from server.review.schedule import parse_instant

    sample = json.loads(
        (Path(__file__).resolve().parents[3] / "fixtures/m5/mistake-replay.json").read_text()
    )
    beginning, confirm, extension, *submissions = sample["timeline"]
    book.now = parse_instant(beginning["at"])
    task = publish(book)["id"]
    original = enter(book, task)["card"]
    origin = sample["origin"]
    for key in ("scopeId", "pointId", "source"):
        assert original[key] == origin[key]
    assert sample["confirm"]["attemptId"] == origin["attemptId"]
    assert sample["variant"]["assignmentId"] == origin["assignmentId"]
    assert sample["variant"]["cardVersion"] != origin["cardVersion"]
    answer(book, original["attemptId"], origin["answer"])
    book.now = parse_instant(confirm["at"])
    payload = sample["confirm"] | {"attemptId": original["attemptId"]}
    item = book.call("one", BASE, payload, 201)
    assert item["source"] == "ATTEMPT" and item["assignmentId"] == task
    assert all(item[k] == confirm[k] for k in ("round", "understoodCount"))
    assert book.call("one", BASE, payload, 201) == item
    path = BASE + "/" + item["mistakeId"]
    book.now = parse_instant(extension["at"])
    book.call("teacher", f"/assignments/{task}/extend", {"deadline": extension["deadline"]})
    [card] = book.call("one", path + "/similar", {"count": 1}, 201)["items"]
    assert card["cardVersion"] == book.alternative
    assert card["mistakeId"] == item["mistakeId"] and card["assignmentId"] == task
    assert all(card[k] == sample["variant"][k] for k in ("source", "scopeId", "pointId", "origin"))
    for step in submissions:
        book.now = parse_instant(step["at"])
        view = answer(book, card["attemptId"], step["answer"])
        assert parse_instant(view["savedAt"]) == parse_instant(submissions[0]["at"])
        assert ("correctAnswer" in view) == step["canExplain"]
        assert ("explanation" in view) == step["canExplain"]
        saved = book.call("one", path)
        assert all(saved[k] == step[k] for k in ("round", "understoodCount"))
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM mistake_rounds").fetchone()[0] == 2
