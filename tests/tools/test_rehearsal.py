"""The defense kit must not require default passwords or update a pre-existing database."""

import sqlite3
import stat
from datetime import datetime

import pytest

from tools.rehearsal import BEIJING, PASS_LIST, prepare


def test_seeded_classroom_is_local_all_roles_and_two_distinct_cohorts(tmp_path, monkeypatch):
    for name in ("MP_EMBED_BASE_URL", "MP_LLM_BASE_URL", "MP_LLM_MODEL", "MP_LLM_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    folder = tmp_path / "rehearsal"
    instant = datetime(2026, 12, 30, 19, 0, tzinfo=BEIJING)
    db = prepare(folder, instant)
    assert stat.S_IMODE(folder.stat().st_mode) & 0o077 == 0
    local_list = folder / PASS_LIST
    assert local_list.is_file() and stat.S_IMODE(local_list.stat().st_mode) & 0o077 == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM accounts").fetchone() == (9,)
        assert conn.execute("SELECT count(*) FROM account_sessions").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM teacher_applications WHERE status='PENDING'"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM course_members WHERE role='STUDENT' GROUP BY course_id ORDER BY 1"
        ).fetchall() == [(4,), (6,)]
        assert conn.execute("SELECT count(*) FROM assignment_extensions").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM answers").fetchone()[0] >= 17
        assert (
            conn.execute(
                "SELECT count(*) FROM review_rounds WHERE due_at<=? AND status='SCHEDULED'",
                (int(instant.timestamp() * 1000),),
            ).fetchone()[0]
            > 0
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    snapshot = db.read_bytes()
    with pytest.raises(FileExistsError):
        prepare(folder, instant)
    assert db.read_bytes() == snapshot
