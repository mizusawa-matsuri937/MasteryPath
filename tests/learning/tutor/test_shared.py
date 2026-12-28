import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from learning.providers.remote import ProviderError
from learning.tutor import cards, shared
from server.context import ApiError

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.sqlite3"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    for migration in (
        "server/migrations/001_workspace.sql",
        "learning/migrations/002_materials.sql",
        "learning/migrations/004_tutor.sql",
    ):
        conn.executescript((ROOT / migration).read_text())
    conn.executescript("""
        CREATE TABLE progress(learner_id TEXT,scope_id TEXT,point_id TEXT,mastery INTEGER,threshold REAL);
        INSERT INTO learners VALUES('a',1),('b',1);
        INSERT INTO scopes VALUES('p','PATH');
        INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('p','a','topic','goal',1,1);
        INSERT INTO modules VALUES('m2','p','second',2),('m1','p','first',1);
        INSERT INTO points VALUES('pt3','p','m2','point 3','概念',1,1),
            ('pt2','p','m1','point 2','概念',1,2),('pt1','p','m1','point 1','记忆',1,1);
    """)
    yield conn
    conn.close()


def test_rolling_minute_is_shared_between_tutor_and_coach(db):
    with pytest.raises(RuntimeError):
        shared.consume(db, "a", 1, "COACH")
    db.execute("BEGIN IMMEDIATE")
    for t in range(10):
        shared.consume(db, "a", t * 1000, "TUTOR" if t % 2 else "COACH")
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    with pytest.raises(ApiError) as error:
        shared.consume(db, "a", 59_999, "TUTOR")
    assert error.value.status == 429
    shared.consume(db, "b", 59_999, "COACH")
    shared.consume(db, "a", 60_000, "TUTOR")
    assert db.execute("SELECT count(*) FROM learning_requests WHERE learner_id='a'").fetchone()[0] == 10
    with pytest.raises(ApiError):
        shared.consume(db, "a", 60_001, "COACH")


def test_default_point_uses_mastery_then_directory_order(db, monkeypatch):
    monkeypatch.setattr(shared, "require_point", lambda db, learner, scope, point: point)
    assert shared.select_point(db, "a", "p", None) == "pt1"
    db.execute("INSERT INTO progress VALUES ('a','p','pt1',75,0.8),('a','p','pt2',0,0.8)")
    assert shared.select_point(db, "a", "p", None) == "pt2"
    db.execute("UPDATE progress SET mastery=35 WHERE point_id='pt2'")
    assert shared.select_point(db, "a", "p", None) == "pt3"
    db.execute("UPDATE points SET active=0 WHERE id='pt3'")
    assert shared.select_point(db, "a", "p", None) == "pt2"
    db.execute("UPDATE progress SET mastery=80")
    with pytest.raises(ApiError, match="自行选择"):
        shared.select_point(db, "a", "p", None)
    with pytest.raises(ApiError) as failure:
        shared.select_point(db, "b", "p", None)
    assert failure.value.status == 403


def test_independent_review_does_not_transmit_basis_or_first_solution():
    class Second:
        def complete(self, messages, **kwargs):
            prompt = messages[-1]["content"]
            assert "A-private" not in prompt and "explanation" not in prompt
            assert json.loads(prompt)["题干"] == "one plus two"
            return '{"answer":"3"}'

    card = {
        "kind": "SHORT",
        "options": [],
        "correctAnswer": "A-private",
        "stem": "one plus two",
        "explanation": "private",
    }
    answer = cards.independent_answer(Second(), "加法", card)
    assert answer == "3" and not cards.matches(card, answer)
    card.update(correctAnswer=" 3  ")
    assert cards.matches(card, "3")


def test_generated_card_must_pass_stable_contract(monkeypatch):
    validated = []
    monkeypatch.setattr(shared, "assessment", lambda: SimpleNamespace(validate_card=validated.append))
    body = {
        "kind": "SHORT",
        "options": [],
        "correctAnswer": "FCFS",
        "stem": "先到先服务的缩写",
        "explanation": "按先后顺序服务。",
    }
    chat = SimpleNamespace(complete=lambda *args, **kw: json.dumps(body))
    result = cards.generate(chat, "调度", "SHORT")
    assert result == validated[0]
    for invalid in ({"cardVersion": "injected"}, {"correctAnswer": ""}, {"kind": "OPEN"}):
        chat = SimpleNamespace(
            complete=lambda *args, invalid=invalid, **kw: json.dumps({**body, **invalid})
        )
        with pytest.raises(ProviderError, match="INVALID_CARD"):
            cards.generate(chat, "调度", "SHORT")
