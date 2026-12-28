import sqlite3
from shutil import copy2

import pytest

from server.db import Database
from server.migrate import MIGRATION_DIRS, migrate


def test_reopen_and_rollback(tmp_path):
    storage = Database(tmp_path / "data" / "sample.sqlite3")
    # 固定 M1 快照，再由升级测试验证本阶段新增的迁移。
    copy2(MIGRATION_DIRS[0] / "001_workspace.sql", tmp_path)
    folders = (tmp_path,)
    assert migrate(storage, folders) == ["001_workspace.sql"]
    assert migrate(storage, folders) == []
    with storage.connection() as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError), storage.transaction(write=True) as db:
        db.execute("INSERT INTO learners VALUES ('a',1)")
        db.execute("INSERT INTO sessions VALUES ('example','missing',0,1)")
    with storage.transaction() as db:
        assert not db.execute("SELECT * FROM learners").fetchall()
        with pytest.raises(sqlite3.OperationalError):
            db.execute("INSERT INTO learners VALUES ('read_only',1)")


def test_migration_batch_is_atomic_and_detects_drift(tmp_path):
    storage = Database(tmp_path / "sample.sqlite3")
    migration = tmp_path / "001_test.sql"
    migration.write_text("""
        CREATE TABLE commands (id INTEGER PRIMARY KEY, command TEXT);
        CREATE TABLE audit (id INTEGER, message TEXT);
        CREATE TRIGGER copy_command AFTER INSERT ON commands BEGIN
          INSERT INTO audit VALUES (NEW.id, NEW.command);
          INSERT INTO audit VALUES (NEW.id, 'done;');
        END;
        INSERT INTO commands VALUES (1,'start');
    """)
    upgrade = tmp_path / "002_bad.sql"
    upgrade.write_text("SELECT missing FROM nope;")
    with pytest.raises(sqlite3.OperationalError):
        migrate(storage, (tmp_path,))
    with storage.transaction() as db:
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='commands'").fetchall()
    upgrade.write_text("SELECT count(*) FROM audit;")
    assert migrate(storage, (tmp_path,)) == [migration.name, upgrade.name]
    with storage.transaction() as db:
        assert [r[0] for r in db.execute("SELECT message FROM audit")] == ["start", "done;"]
    migration.write_text("SELECT 1;")
    with pytest.raises(RuntimeError, match="已应用迁移被修改"):
        migrate(storage, (tmp_path,))


def test_database_created_for_owner_preserves_existing_mode(tmp_path):
    storage = Database(tmp_path / "sample.sqlite3")
    copy2(MIGRATION_DIRS[0] / "001_workspace.sql", tmp_path)
    migrate(storage, (tmp_path,))
    assert storage.path.stat().st_mode & 0o777 == 0o600
    storage.path.chmod(0o640)
    migrate(storage, (tmp_path,))
    assert storage.path.stat().st_mode & 0o777 == 0o640
