import json
import sqlite3
from pathlib import Path

import pytest

from server.context import ApiError
from server.reports.disclosure import frequencies
from server.reports.statistics import _activity, classroom, personal
from server.reports.windows import Window
from server.review.schedule import MINUTE, parse_instant, reschedule

from .history import END, START, answer, instant, mistake, question, revise

PERIOD = Window.dates("2026-12-01", "2026-12-30", END)
API = "/api/v1/reports/"
QUERY = {"scopeId": "alpha", "start": "2026-12-01", "end": "2026-12-30"}


def test_period_mean_zero_unanswered_same_point_and_late_history(room):
    store, _ = room
    sample = json.loads(
        (Path(__file__).resolve().parents[3] / "fixtures/m4/report-history.json").read_text()
    )
    with store.transaction(write=True) as db:
        for event in sample["events"]:
            now = parse_instant(event["at"])
            for i in range(event["attempts"]):
                answer(db, event["student"], "p1", now + 1000 * i, event["result"])
        for checkpoint in sample["checkpoints"]:
            period = Window(parse_instant(sample["start"]), parse_instant(checkpoint["end"]), END)
            report = classroom(db, "teacher", "alpha", period)
            assert report["status"] == ("READY" if checkpoint["disclose"] else "HIDDEN")
            if checkpoint["disclose"]:
                [point] = report["points"]
                assert point["mastery"] == checkpoint["mean"]
                assert set(point) == {"name", "pointId", "mastery"}
            else:
                assert report["points"] == [] and report["hidden"]["points"]
        assert personal(db, "s1", "alpha", period)["reviews"] == {"completed": 1, "due": 1, "rate": 1}
        assert personal(db, "s6", "alpha", period)["points"] == []


def test_period_end_last_grade_same_millisecond_streak_gaps_and_open_ignored(room):
    store, _ = room
    with store.transaction(write=True) as db:
        for day in [24, 26, 27, 28]:
            answer(db, "s1", "p1", instant(day), "correct")
        answer(db, "s1", "p1", instant(28), "incorrect")
        answer(db, "s1", "p1", instant(28), "ungraded")
        answer(db, "s1", "p1", instant(29), "ungraded")
        answer(db, "s1", "p1", instant(30), "correct")
        old = personal(db, "s1", "alpha", Window.dates("2026-12-28", "2026-12-28", END))
        assert old["gradedCount"] == 2 and old["streakDays"] == 3
        assert old["points"][0]["mastery"] == 0.7 and not old["points"][0]["mastered"]
        blank = personal(db, "s1", "alpha", Window.dates("2026-12-29", "2026-12-29", END))
        assert blank["points"] == old["points"] and blank["gradedCount"] == blank["streakDays"] == 0
        latest = personal(db, "s1", "alpha", PERIOD)
        assert latest["points"][0]["mastery"] == 0.9 and latest["points"][0]["mastered"]
        assert latest["streakDays"] == 1
        assert personal(db, "s2", "alpha", PERIOD)["status"] == "EMPTY"


def test_activity_aggregates_by_beijing_day_including_prior_streak(room):
    store, _ = room
    midnight = instant(30, 0)
    period = Window.dates("2026-12-30", "2026-12-30", midnight + 20)
    with store.transaction(write=True) as db:
        answer(db, "s1", "p1", midnight - 1, "incorrect")
        for n in range(21):
            answer(db, "s1", "p1", midnight + n, "correct")
        answer(db, "s1", "p2", midnight + 20, "ungraded")
        answer(db, "s1", "p1", midnight + 21, "correct")
        answer(db, "s2", "p1", midnight, "correct")
    with store.transaction() as db:
        rows = 0

        def count_rows(cursor, values):
            nonlocal rows
            rows += 1
            return sqlite3.Row(cursor, values)

        db.row_factory = count_rows
        assert _activity(db, "s1", "alpha", period) == (21, 2)
        assert rows <= 2


@pytest.mark.parametrize(
    "case,completed,due",
    [("early", 0, 0), ("late", 0, 1), ("open", 0, 1), ("done", 1, 1), ("deferred", 1, 1)],
)
def test_report_review_table_3_1_and_completion_before_new_due(room, case, completed, due):
    from server.assessment import submission

    store, _ = room
    at = instant(29)
    with store.transaction(write=True) as db:
        first = answer(db, "s1", "p1", at, "incorrect")
        rid = db.execute(
            "SELECT id FROM review_rounds WHERE opened_by=?", (first["attemptId"],)
        ).fetchone()[0]
        if case in ("early", "late", "deferred"):
            change = at + (9 if case == "early" else 15) * MINUTE
            reschedule(db, "s1", rid, instant(30), change)
        if case == "open":
            answer(db, "s1", "p1", at + 16 * MINUTE, "ungraded")
        if case in ("done", "deferred"):
            completed_attempt = answer(db, "s1", "p1", at + 16 * MINUTE, "correct")
            for _ in range(2):
                saved = submission.submit(
                    db, "s1", completed_attempt["attemptId"], "个人答文不可披露", at + 17 * MINUTE
                )
                assert saved["result"] == "correct"
        item = personal(db, "s1", "alpha", Window.dates("2026-12-29", "2026-12-29", END))
        assert item["reviews"] == {
            "due": due,
            "completed": completed,
            "rate": completed / due if due else None,
        }
        before = personal(db, "s1", "alpha", Window(START, at + 9 * MINUTE, END))
        assert before["reviews"] == {"due": 0, "completed": 0, "rate": None}


def test_corrected_deleted_causes_confirmed_at_and_repeat_askers(room):
    store, _ = room
    with store.transaction(write=True) as db:
        for i in range(1, 6):
            learner = f"s{i}"
            key = mistake(db, learner, "概念不清", instant(27))
            revise(db, key, "审题不清", instant(29), 2)
            db.execute("UPDATE mistakes SET deleted_at=? WHERE id=?", (instant(30), key))
            for _ in range(2):
                question(db, learner, "进程调度", instant(27))
        prior = Window.dates("2026-12-26", "2026-12-28", END)
        after = Window.dates("2026-12-29", "2026-12-30", END)
        assert personal(db, "s1", "alpha", prior)["causes"] == [{"name": "概念不清", "count": 1}]
        assert personal(db, "s1", "alpha", PERIOD)["causes"] == [{"name": "审题不清", "count": 1}]
        assert not personal(db, "s1", "alpha", after)["causes"]
        old = classroom(db, "teacher", "alpha", prior)
        assert old["causes"] == [{"name": "概念不清", "count": 5}]
        assert old["topics"] == [{"name": "进程调度", "count": 5}]
        mistake(db, "s1", "概念不清", instant(27))
        mistake(db, "s1", None, instant(27))
        assert personal(db, "s1", "alpha", prior)["causes"] == [
            {"name": "概念不清", "count": 2},
            {"name": "未归类", "count": 1},
        ]
        report = classroom(db, "teacher", "alpha", PERIOD)
        assert report["causes"] == [{"name": "审题不清", "count": 5}] and report["hidden"]["causes"]
        assert "不可披露" not in json.dumps(report, ensure_ascii=False)


def test_comparable_merge_recounts_people_and_does_not_release_difference(room):
    store, _ = room
    with store.transaction(write=True) as db:
        for n in (1, 2, 3, 4, 1):
            question(db, f"s{n}", "小组甲", instant(27))
        for n in (2, 4):
            question(db, f"s{n}", "小组乙", instant(27))
        hidden = classroom(db, "teacher", "alpha", PERIOD)
        assert hidden["status"] == "HIDDEN" and not hidden["topics"]
        question(db, "s5", "小组乙", instant(27))
        combined = classroom(db, "teacher", "alpha", PERIOD)
        assert combined["topics"] == [{"name": "其他提问主题（合并）", "count": 5}]
        for i in range(1, 5):
            answer(db, f"s{i}", "p1", instant(27), "incorrect")
        for i in (4, 5):
            answer(db, f"s{i}", "p2", instant(27), "correct")
        [merged] = classroom(db, "teacher", "alpha", PERIOD)["points"]
        assert "合并" in merged["name"] and merged["mastery"] == 0.06
    pairs = [("总项", str(i)) for i in range(6)] + [("子项", str(i)) for i in range(5)]
    visible, hidden = frequencies(pairs, "小项")
    assert visible == [{"name": "子项", "count": 5}] and hidden
    groups = [("总项", str(i)) for i in range(11)] + [
        ("甲" if i < 5 else "乙", str(i)) for i in range(10)
    ]
    visible, hidden = frequencies(groups, "小项")
    assert {r["name"] for r in visible} == {"甲", "乙"} and hidden


def test_explicit_past_course_membership_snapshot_after_switch(room):
    store, _ = room
    with store.transaction(write=True) as db:
        for n in range(1, 6):
            answer(db, f"s{n}", "p1", instant(27), "correct")
        db.execute("DELETE FROM course_members WHERE course_id='alpha' AND learner_id='s1'")
        db.execute(
            """INSERT INTO membership_history(course_id,learner_id,old_role,new_role,changed_by,changed_at)
                      VALUES('alpha','s1','STUDENT',NULL,'s1',?)""",
            (instant(29),),
        )
        historical = classroom(db, "teacher", "alpha", Window.dates("2026-12-26", "2026-12-28", END))
        assert historical["points"][0]["mastery"] == 0.2
        assert classroom(db, "teacher", "alpha", PERIOD)["status"] == "HIDDEN"
        with pytest.raises(ApiError):
            personal(db, "s1", "alpha", PERIOD)


@pytest.mark.parametrize("person", ["s1", "admin", "helper"])
def test_instructor_authorization_precedes_stats_reads(room, person):
    store, _ = room
    observed = set()

    def trace(action, table, column, db, source):
        if action == sqlite3.SQLITE_READ:
            observed.add(table)
        return sqlite3.SQLITE_OK

    with store.transaction() as db:
        db.set_authorizer(trace)
        with pytest.raises(ApiError) as err:
            classroom(db, person, "alpha", PERIOD)
        assert err.value.status == 403
        assert observed.isdisjoint(
            {
                "membership_history",
                "answers",
                "attempts",
                "mistakes",
                "mistake_revisions",
                "tutor_questions",
                "review_rounds",
                "points",
            }
        )


def test_extra_group_must_not_mask_an_unsafe_difference_and_exact_partition_is_allowed():
    whole = [("全体", str(i)) for i in range(11)]
    parts = [("甲" if i < 5 else "乙", str(i)) for i in range(10)]
    extra = [("丙", str(i)) for i in (0, 1, 2, 3, 10)]
    # 全体 - 甲 - 乙 仅一人。丙的加入不能使全体重新开放。
    released, hidden = frequencies(whole + parts + extra, "小组")
    assert hidden and {r["name"] for r in released} == {"甲", "乙", "丙"}
    # 完整分割成两个各 5 人、无交集的子组，没有可被反推的小组。
    released, hidden = frequencies(whole[:10] + parts, "小组")
    assert not hidden and len(released) == 3


def test_disclosure_mask_matches_exhaustive_union_for_small_cohorts():
    from itertools import combinations
    from random import Random

    from server.reports.disclosure import _reveals_remainder

    rng = Random(11)
    for size in range(10, 18):
        people = list(map(str, range(size)))
        whole = frozenset(people)
        for _ in range(28):
            groups = {frozenset(rng.sample(people, rng.randrange(5, size))) for _ in range(5)}
            expected = any(
                0 < len(whole.difference(*choice)) < 5
                for length in range(1, len(groups) + 1)
                for choice in combinations(groups, length)
            )
            assert _reveals_remainder(whole, groups) == expected
