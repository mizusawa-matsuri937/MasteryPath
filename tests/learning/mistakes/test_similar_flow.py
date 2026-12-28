"""真实合成账号、课程题库、错题与判分；测试只替换生成服务，不建立网络连接。"""

import pytest

from learning.providers.remote import ProviderError
from learning.tutor import shared
from tests.learning.course.test_assignments import (
    END,
    EXTENDED_AT,
    INITIAL,
    _teacher_card,
    answer,
    enter,
    publish,
)
from tests.learning.mistakes.test_similar_generation import Script, draft

REPORTS = "/feedback/reports"


def mock(monkeypatch, *outputs):
    script = Script(*outputs)
    monkeypatch.setattr(shared, "get_chat", lambda db: script)
    return script


def create(book, actor="one", **fields):
    return book.call(actor, "/mistakes", book.draft | fields, 201)["mistakeId"]


def similar(book, key, count=1, *, actor="one", status=201):
    return book.call(actor, f"/mistakes/{key}/similar", {"count": count}, status)


def report(book, card):
    return book.call(
        "one", "/feedback/report", {"attemptId": card["attemptId"], "reason": "请核对题意。"}, 201
    )


def test_teacher_filter_precedes_count_and_does_not_construct_chat(book, monkeypatch):
    def unexpected(*args):
        pytest.fail("教师题已足够，不应访问模型。")

    monkeypatch.setattr(shared, "get_chat", unexpected)
    key = create(book, stem="先到先服务的英文缩写是什么 ?")
    with book.database.transaction(write=True) as db:
        first = _teacher_card(db, stem="另一道可用教师题")
        second = _teacher_card(db, stem="另一个情境")
        _teacher_card(db, stem="另一个情境？")
        _teacher_card(db, "b", stem="其他班的题")
    cards = similar(book, key, 3)["items"]
    assert len(cards) == 3 and all(
        c["origin"] == "TEACHER" and c["scopeId"] == "course-a" for c in cards
    )
    assert {book.alternative, first} <= {c["cardVersion"] for c in cards}
    assert all(c["cardVersion"] != book.version for c in cards)
    assert len([c for c in cards if c["stem"].startswith("另一个情境")]) == 1
    assert second != first


def test_one_missing_slot_is_solved_independently_and_graded_once(book, monkeypatch):
    model = mock(
        monkeypatch, draft(), {"answer": "B"}, draft("另一种调度策略优先运行什么任务？"), {"answer": "A"}
    )
    key = create(book, stem="私人确认稿哨兵", answer="本人初答哨兵")
    result = similar(book, key, 3)
    assert (
        len(model.calls) == 4
        and "私人确认稿哨兵" not in str(model.calls)
        and "本人初答哨兵" not in str(model.calls)
    )
    assert result["notice"].startswith("AI 生成，仅供参考")
    assert [c["origin"] for c in result["items"]] == ["TEACHER", "TEACHER", "AI"]
    assert all(
        c["mistakeId"] == key and c["source"] == "SIMILAR" and "correctAnswer" not in c
        for c in result["items"]
    )
    [ai] = [c for c in result["items"] if c["origin"] == "AI"]
    submitted = answer(book, ai["attemptId"], "A")
    assert submitted["result"] == "correct"
    assert answer(book, ai["attemptId"], "A") == submitted
    detail = book.call("one", f"/mistakes/{key}")
    assert (detail["round"], detail["understoodCount"]) == (2, 1)
    assert len(detail["attempts"]) == 3 and sum(bool(a["feedback"]) for a in detail["attempts"]) == 1
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='AI'").fetchone()[0] == 1


def test_conflict_keeps_only_teachers_unavailable_without_teachers_gives_reading_advice(
    book, monkeypatch
):
    model = mock(
        monkeypatch,
        draft(),
        {"answer": "B"},
        draft("再拟一题"),
        {"answer": "B"},
        ProviderError("PROVIDER_TIMEOUT"),
    )
    key = create(book)
    partial = similar(book, key, 3)
    assert len(model.calls) == 4 and len(partial["items"]) == 2 and "教师题" in partial["notice"]
    empty = similar(book, create(book, pointId="extra", clientId="other"))
    assert len(model.calls) == 5 and empty["items"] == [] and "回看" in empty["notice"]
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='AI'").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 2


def test_limits_ownership_and_no_client_source_override(book, monkeypatch):
    model = mock(monkeypatch)
    key = create(book)
    for count in [0, 4, True, "1"]:
        assert similar(book, key, count, status=422)["code"] == "INVALID_INPUT"
    for actor in ("two", "teacher", "assistant", "other", "admin"):
        assert similar(book, key, actor=actor, status=403)["code"] == "ACCESS_DENIED"
    book.call("one", f"/mistakes/{key}/similar", {"count": 1, "assignmentId": "changed"}, 422)
    assert model.calls == []


def test_extension_skips_linked_and_leaking_versions_and_does_not_call_model(book, monkeypatch):
    model = mock(monkeypatch)
    task = publish(book)["id"]
    attempt = enter(book, task)["card"]["attemptId"]
    answer(book, attempt, "RR")
    key = create(book, attemptId=attempt)
    with book.database.transaction(write=True) as db:
        _teacher_card(db, stem="无害题面但解释中隐藏答案", correctAnswer="OTHER", explanation="ＦＣＦＳ")
        _teacher_card(db, stem="题面写出F C F S", correctAnswer="OTHER")
    book.now = EXTENDED_AT
    book.call("teacher", f"/assignments/{task}/extend", {"deadline": "2026-12-31T20:00:00+08:00"})
    book.now = INITIAL
    [selected] = similar(book, key, 3)["items"]
    assert selected["cardVersion"] == book.alternative and selected["assignmentId"] == task
    feedback = answer(book, selected["attemptId"], "X")
    assert "correctAnswer" not in feedback and "explanation" not in feedback
    assert answer(book, selected["attemptId"], "X") == feedback
    assert not model.calls
    book.now = END
    assert answer(book, selected["attemptId"], "X")["correctAnswer"] == "RR"


def test_teacher_report_excludes_only_this_students_old_version(book, monkeypatch):
    model = mock(monkeypatch, ProviderError("MODEL_UNAVAILABLE"))
    stem = "先到先服务的英文缩写是什么？"
    key = create(book, stem=stem)
    [card] = similar(book, key)["items"]
    record = report(book, card)
    assert record["mistakeId"] == key and not record["canCorrect"]
    book.call("one", f"{REPORTS}/{record['id']}/correct", draft(), 403)
    assert similar(book, key)["items"] == [] and len(model.calls) == 1
    other = create(book, "two", stem=stem)
    assert similar(book, other, actor="two")["items"][0]["cardVersion"] == book.alternative
    with book.database.transaction(write=True) as db:
        updated = _teacher_card(db, previous=book.alternative, stem="修订后的教师题")
    assert similar(book, key)["items"][0]["cardVersion"] == updated


def test_report_pauses_variants_until_independent_review_and_preserves_history(book, monkeypatch):
    model = mock(monkeypatch, draft(), {"answer": "A"}, draft(), {"answer": "B"}, {"answer": "A"})
    key = create(book, pointId="extra")
    [card] = similar(book, key)["items"]
    record = report(book, card)
    assert record["canCorrect"] and record["scopeName"] == "课程" and record["pointName"] == "内存"
    assert record["quarantined"] and report(book, card)["id"] == record["id"]
    assert not similar(book, key)["items"]
    assert len(model.calls) == 3
    url = f"{REPORTS}/{record['id']}"
    book.call("two", url + "/correct", draft(), 403)
    corrected = book.call("one", url + "/correct", draft(explanation="核查后新解析"))
    assert corrected["correction"]["explanation"] == "核查后新解析"
    assert book.call("one", url + "/review", {}, 409)["code"] == "REVIEW_CONFLICT"
    assert answer(book, card["attemptId"], "A", status=409)["code"] == "CARD_UNAVAILABLE"
    resolved = book.call("one", url + "/review", {})
    assert resolved["status"] == "RESOLVED" and not resolved["canCorrect"]
    updated = book.call("one", f"/attempts/{card['attemptId']}/retry", {}, 201)
    assert updated["cardVersion"] == resolved["replacementVersion"] != card["cardVersion"]
    assert updated["mistakeId"] == key
    assert answer(book, updated["attemptId"], "A")["explanation"] == "核查后新解析"
    assert book.call("one", f"/attempts/{card['attemptId']}")["card"]["status"] == "RETIRED"


def test_assignment_change_between_correction_and_review_rechecks_without_model(book, monkeypatch):
    model = mock(monkeypatch, draft(), {"answer": "A"}, {"answer": "A"})
    key = create(book)
    card = similar(book, key, 3)["items"][-1]
    record = report(book, card)
    url = f"{REPORTS}/{record['id']}"
    book.call("one", url + "/correct", draft())
    publish(book)
    held = book.call("one", REPORTS)["items"][0]
    assert not held["canCorrect"] and "card" not in held and "correction" not in held
    assert book.call("one", url + "/review", {}, 403)["code"] == "ANSWER_RESTRICTED"
    assert len(model.calls) == 2
    book.now = INITIAL
    assert book.call("one", REPORTS)["items"][0]["canCorrect"]
    assert book.call("one", url + "/review", {})["status"] == "RESOLVED"


@pytest.mark.parametrize(
    "change,error,status",
    [
        ("role", "ACCESS_DENIED", 403),
        ("deleted", "MISTAKE_DELETED", 409),
        ("revision", "REVISION_CONFLICT", 409),
    ],
)
def test_authority_and_mistake_revision_rechecked_between_model_calls(
    book, monkeypatch, change, error, status
):
    key = create(book, pointId="extra")

    def mutate():
        with book.database.transaction(write=True) as db:
            db.execute(
                {
                    "role": "DELETE FROM course_members WHERE course_id='course-a' AND learner_id='one'",
                    "deleted": "UPDATE mistakes SET deleted_at=1",
                    "revision": "UPDATE mistakes SET revision=revision+1",
                }[change]
            )
        return draft()

    model = mock(monkeypatch, mutate)
    assert similar(book, key, status=status)["code"] == error
    assert len(model.calls) == 1
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0


def test_late_teacher_version_wins_over_generated_fill(book, monkeypatch):
    def insert():
        with book.database.transaction(write=True) as db:
            _teacher_card(db, stem="在途补录的第三题")
        return {"answer": "A"}

    model = mock(monkeypatch, draft(), insert)
    result = similar(book, create(book), 3)
    assert len(model.calls) == 2
    assert [c["origin"] for c in result["items"]] == ["TEACHER"] * 3
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='AI'").fetchone()[0] == 0


def test_atomic_failure_rolls_back_all_issued_versions(book, monkeypatch):
    mock(monkeypatch, draft(), {"answer": "A"})
    key = create(book)
    with book.database.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER fail_after_ai AFTER INSERT ON attempts
           WHEN (SELECT origin FROM card_versions WHERE id=NEW.card_version)='AI'
           BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END""")
    assert similar(book, key, 3, status=503)["code"] == "STORAGE_UNAVAILABLE"
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='AI'").fetchone()[0] == 0


def test_newly_restricted_mistake_discards_inflight_candidate_before_second_call(book, monkeypatch):
    key = create(book)

    def new_assignment():
        publish(book)
        return draft()

    model = mock(monkeypatch, new_assignment)
    received = similar(book, key, 3)
    assert len(model.calls) == 1
    assert [q["cardVersion"] for q in received["items"]] == [book.alternative]
    assert "FCFS" not in str(received) and "correctAnswer" not in str(received)
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='AI'").fetchone()[0] == 0
