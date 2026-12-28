from copy import deepcopy

import pytest

from server.assessment import get_attempt, issue, pause_card, restore_card, saved_event, validate_card
from server.assessment.cards import grade, load_version
from server.context import ApiError

SINGLE = {
    "kind": "SINGLE",
    "stem": "选择就绪状态",
    "options": [{"label": "A", "text": "就绪"}, {"label": "B", "text": "阻塞"}],
    "correctAnswer": "A",
    "explanation": "可以投入运行。",
    "direction": "比较两个状态的条件。",
}


@pytest.mark.parametrize(
    "case",
    [
        {},
        {"kind": "SHORT", "stem": "无答案"},
        {"kind": "OPEN", "stem": "\u200b"},
        {"kind": "OPEN", "stem": "讨论", "options": [{"label": "A", "text": "一个选项"}]},
        SINGLE | {"correctAnswer": "C"},
        SINGLE | {"correctAnswer": ["A", "B"]},
        SINGLE | {"options": [{"label": "A", "text": "B"}, {"label": "B", "text": "阻塞"}]},
        SINGLE | {"options": [{"label": "A", "text": "就绪"}, {"label": "B", "text": "就绪"}]},
        SINGLE | {"options": [{"label": "A", "text": "就绪"}, {"label": "A", "text": "阻塞"}]},
        SINGLE | {"options": []},
        SINGLE | {"assignmentId": "fake"},
        SINGLE | {"correctAnswer": " "},
        SINGLE | {"stem": "x" * 4001},
    ],
)
def test_invalid_card_must_not_be_issued(case, client, study, clock):
    with (
        pytest.raises(ApiError) as exc,
        client.app.state.services.database.transaction(write=True) as db,
    ):
        issue(db, **study, source="TUTOR", now=clock.now, card=case)
    assert exc.value.code == "INVALID_CARD"
    with client.app.state.services.database.transaction() as db:
        assert not db.execute("SELECT 1 FROM card_versions").fetchone()
        assert not db.execute("SELECT 1 FROM attempts").fetchone()


@pytest.mark.parametrize(
    "card,answers",
    [
        (SINGLE, [("A", "correct"), ("就绪", "correct"), ("阻塞", "incorrect"), ("B", "incorrect")]),
        (
            SINGLE | {"correctAnswer": "就绪"},
            [("A", "correct"), ("就绪", "correct"), ("a", "incorrect")],
        ),
        (
            {"kind": "SHORT", "stem": "算法名称", "correctAnswer": "Round  Robin"},
            [
                ("  Round \t\nRobin  ", "correct"),
                ("round robin", "incorrect"),
                ("RoundRobin", "incorrect"),
            ],
        ),
        ({"kind": "OPEN", "stem": "思考"}, [("任何有内容的回答", "ungraded")]),
    ],
)
def test_deterministic_grading_no_private_fields(client, study, clock, card, answers):
    with client.app.state.services.database.transaction(write=True) as db:
        public = issue(db, **study, source="TUTOR", now=clock.now, card=deepcopy(card))
        assert public["origin"] == "AI" and public["status"] == "ACTIVE"
        assert not {"correctAnswer", "learnerId", "direction", "explanation"}.intersection(public)
        assert get_attempt(db, study["learner_id"], public["attemptId"], clock.now) == {
            "card": public,
            "feedback": None,
        }
        assert saved_event(db, public["attemptId"]) is None
        version = load_version(db, public["cardVersion"])
        assert [grade(version, s) for s, _ in answers] == [g for _, g in answers]
        assert validate_card(card)["stem"] == card["stem"]


def test_reported_versions_do_not_replace_history(client, study, clock):
    with client.app.state.services.database.transaction(write=True) as db:
        first = issue(db, **study, source="TUTOR", now=clock.now, card=SINGLE)
        old = first["cardVersion"]
        pause_card(db, old)
        assert load_version(db, old)["status"] == "REPORTED"
        with pytest.raises(ApiError, match="暂停"):
            issue(db, **study, source="TUTOR", now=clock.now, card={"cardVersion": old})
        later = restore_card(db, old, SINGLE | {"stem": "修订后"}, clock.now)
        assert load_version(db, old)["status"] == "RETIRED"
        assert load_version(db, old)["stem"] == SINGLE["stem"]
        assert load_version(db, old, latest=True)["id"] == later
        assert load_version(db, later)["stem"] == "修订后"


@pytest.mark.parametrize("binding", [{"assignment_id": ""}, {"assignment_id": "x"}, {"mistake_id": ""}])
def test_caught_policy_error_does_not_commit_orphan_card(client, study, clock, binding):
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        valid = issue(db, **study, source="TUTOR", now=clock.now, card=SINGLE)
        with pytest.raises(ApiError) as exc:
            issue(db, **study, source="TUTOR", now=clock.now, card=SINGLE, **binding)
        assert exc.value.code == "ACCESS_DENIED" and db.in_transaction
    with store.transaction() as db:
        assert [r[0] for r in db.execute("SELECT id FROM card_versions")] == [valid["cardVersion"]]
        assert [r[0] for r in db.execute("SELECT id FROM attempts")] == [valid["attemptId"]]


def test_retire_related_reuses_one_verified_version_without_cross_binding(client, study, clock):
    from server.assessment import retire_related
    from server.assessment.cards import register

    other_point = client.get("/api/v1/paths/" + study["scope_id"]).json()["modules"][0]["points"][1][
        "id"
    ]
    with client.app.state.services.database.transaction(write=True) as db:

        def add(origin="AI", **overrides):
            return register(db, **(study | overrides), origin=origin, card=SINGLE, now=clock.now)

        primary, related = add(), add()
        with pytest.raises(ApiError):
            retire_related(db, related, primary)
        pause_card(db, primary)
        pause_card(db, related)
        db.execute("INSERT INTO learners VALUES ('other_author',?)", (clock.now,))
        for candidate in (
            primary,
            "invalid",
            add("SELF"),
            add("TEACHER"),
            add(point_id=other_point),
            add(learner_id="other_author"),
        ):
            with pytest.raises(ApiError) as exc:
                retire_related(db, related, candidate)
            assert exc.value.code == "CARD_UNAVAILABLE"
            assert load_version(db, related)["status"] == "REPORTED"
        before = db.execute("SELECT COUNT(*) FROM card_versions").fetchone()[0]
        revised = restore_card(db, primary, SINGLE | {"stem": "复核题干"}, clock.now)
        retire_related(db, related, revised)
        assert db.execute("SELECT COUNT(*) FROM card_versions").fetchone()[0] == before + 1
        for old in (primary, related):
            assert load_version(db, old)["status"] == "RETIRED"
            assert load_version(db, old, latest=True)["id"] == revised
            assert load_version(db, old)["stem"] == SINGLE["stem"]
        with pytest.raises(ApiError):
            retire_related(db, related, revised)
