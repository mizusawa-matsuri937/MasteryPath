"""使用真实 SQLite、资料解析与临时目录恢复，不访问个人数据库或外部网络。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from shutil import copy2

import pytest
from fastapi.testclient import TestClient

from deploy.backup import BACKUP, BackupError, daily, restore, verify
from server.db import Database
from server.main import create_app
from server.migrate import MIGRATION_DIRS, migrate
from tools.make_handouts import make_pdf

from .test_assessment import API, self_card, send


@pytest.fixture
def storage_env(monkeypatch):
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.delenv("MP_EMBED_BASE_URL", raising=False)


def test_upgrade_from_m1_and_restore_consistent_snapshot(tmp_path, clock, storage_env):
    source = tmp_path / "upgrade.sqlite3"
    live = Database(source)
    frozen = tmp_path / "m1"
    frozen.mkdir()
    for root, name in zip(MIGRATION_DIRS, ("001_workspace.sql", "002_materials.sql"), strict=True):
        copy2(root / name, frozen)
    assert migrate(live, (frozen,)) == ["001_workspace.sql", "002_materials.sql"]
    # M1 结构下的真实归属、关联和旧片段。无需借助当前 Web 或模拟服务。
    from secrets import token_urlsafe

    from contracts.materials import Original
    from learning.library import create_engine
    from server.context import COOKIE_NAME, session_hash

    token = token_urlsafe(32)
    engine = create_engine()
    pdf = make_pdf(8, "The scheduler selects a ready task.")
    original = Original("lib", "doc", "old", "lecture.pdf", "application/pdf", pdf)
    parsed = engine.prepare(original)
    assert parsed.status == "READY"
    with live.transaction(write=True) as db:
        db.execute("INSERT INTO learners VALUES('learner',1)")
        db.execute(
            "INSERT INTO sessions VALUES(?,'learner',1,?)", (session_hash(token), clock.now + 86_400_000)
        )
        db.execute("INSERT INTO scopes VALUES('p','PATH')")
        db.execute(
            "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('p','learner','OS','',1,1)"
        )
        db.execute("INSERT INTO modules VALUES('m','p','Module',1)")
        db.execute("INSERT INTO points VALUES('pt','p','m','Scheduler','概念',1,1)")
        db.execute("INSERT INTO libraries VALUES('lib','learner','Library',1)")
        db.execute("INSERT INTO scope_libraries VALUES('p','lib',1)")
        db.execute(
            "INSERT INTO documents(id,library_id,name,latest_candidate_id,created_at) VALUES('doc','lib','lecture.pdf','old',1)"
        )
        db.execute("""INSERT INTO document_versions(id,document_id,version_number,name,media_type,created_at,status,allow_ocr)
                      VALUES ('old','doc',1,'lecture.pdf','application/pdf',1,'PROCESSING',0)""")
        db.execute("INSERT INTO version_originals VALUES('old',?)", (pdf,))
        engine.store(db, original, parsed)
        db.execute("UPDATE document_versions SET status='READY' WHERE id='old'")
        db.execute(
            "UPDATE documents SET active_version_id='old',latest_candidate_id=NULL WHERE id='doc'"
        )
    with TestClient(create_app(source, clock=clock)) as client:
        client.cookies.set(COOKIE_NAME, token)
        assert client.get(API + "/session").json()["learnerId"] == "learner"
        assert client.get(API + "/paths/p").json()["topic"] == "OS"
        old = client.post(API + "/paths/p/search", json={"query": "scheduler"}).json()["hits"][0]
        assert old["page"] == 8
        replacement = client.post(
            API + "/libraries/lib/documents",
            data={"documentId": "doc"},
            files={
                "file": (
                    "lecture.pdf",
                    make_pdf(10, "The scheduler selects a ready task."),
                    "application/pdf",
                )
            },
        )
        assert replacement.status_code == 201 and replacement.json()["status"] == "READY"
        card = self_card(client, {"scope_id": "p", "point_id": "pt"})
        wrong = send(client, card, "wrong")
        assert wrong["mastery"] == 0 and wrong["result"] == "incorrect"
        # 写事务尚未提交，此时在线备份不得混入未提交内容。
        with live.transaction(write=True) as db:
            db.execute("UPDATE paths SET topic='NEW' WHERE id='p'")
            folder = daily(source, tmp_path / "backups")
        assert client.get(API + "/paths/p").json()["topic"] == "NEW"
        assert (
            send(client, self_card(client, {"scope_id": "p", "point_id": "pt"}), "FCFS")["mastery"]
            == 0.2
        )
    info = verify(folder)
    assert info["summary"]["counts"]["answers"] == 1
    assert info["summary"]["counts"]["scheduled"] == 1
    assert info["summary"]["counts"]["version_originals"] == 2
    target = tmp_path / "recovered.sqlite3"
    assert restore(folder, target) == info["summary"]
    assert target.stat().st_mode & 0o077 == 0
    with TestClient(create_app(target, clock=clock)) as recovered:
        recovered.cookies.set(COOKIE_NAME, token)
        assert recovered.get(API + "/paths/p").json()["topic"] == "OS"
        retrieved = recovered.get(API + "/attempts/" + card["attemptId"]).json()["feedback"]
        assert retrieved == wrong
        assert recovered.get(API + "/versions/old/original").content == pdf
        old_chunk = recovered.get(API + "/versions/old/chunks/" + old["chunkId"]).json()
        assert old_chunk["historical"] and old_chunk["page"] == 8
        latest = recovered.post(API + "/paths/p/search", json={"query": "scheduler"}).json()["hits"]
        assert latest and {r["page"] for r in latest} == {10}
        clock.now += 600_000
        [due] = recovered.get(API + "/reviews").json()["items"]
        assert due["dueAt"] == wrong["dueAt"] and due["mastery"] == 0


def test_daily_retention_preserves_unrelated_files_and_will_not_overwrite(storage, tmp_path):
    root = tmp_path / "backups"
    root.mkdir()
    unrelated = root / "full-2024-01-01"
    unrelated.mkdir()
    (unrelated / "owner-note").write_text("outside backup scope")
    migrate(Database(storage))
    base = date(2026, 12, 21)
    snapshots = [daily(storage, root, today=base + timedelta(days=days)) for days in range(10)]
    assert [i for i, snapshot in enumerate(snapshots) if snapshot.exists()] == list(range(3, 10))
    assert (unrelated / "owner-note").read_text() == "outside backup scope"
    for snapshot in snapshots[-7:]:
        assert verify(snapshot)["summary"]["counts"]["answers"] == 0
    last = snapshots[-1]
    assert daily(storage, root, today=base + timedelta(days=9)) == last
    with pytest.raises(BackupError, match="已存在"):
        restore(last, storage)
    stale = tmp_path / "stale.sqlite3"
    Path(str(stale) + "-wal").touch()
    with pytest.raises(BackupError, match="已存在"):
        restore(last, stale)
    (last / BACKUP).write_bytes(b"broken test snapshot")
    with pytest.raises(BackupError, match="校验不一致"):
        restore(last, tmp_path / "do-not-restore.sqlite3")
    assert not (tmp_path / "do-not-restore.sqlite3").exists()


def test_concurrent_daily_calls_reuse_one_verified_snapshot(storage, tmp_path):
    migrate(Database(storage))
    root = tmp_path / "archive"
    with ThreadPoolExecutor(max_workers=4) as pool:
        snapshots = list(pool.map(lambda _: daily(storage, root), range(4)))
    assert len(set(snapshots)) == 1 and len(list(root.glob("full-*"))) == 1
    assert verify(snapshots[0])["summary"]["counts"]["paths"] == 0
