"""离线验证两次迭代的快照导入和下架版本不回流。只读临时合成库。"""

import json
from io import BytesIO
from shutil import copyfile

import pytest
from PIL import Image

from deploy.backup import LEGACY_FORMAT, METADATA, BackupError, daily, verify
from deploy.recovery import rehearse
from server.db import Database
from server.migrate import MIGRATION_DIRS, migrate
from server.review.schedule import apply, plan

from .history import END, answer, mistake, seed


def _legacy_history(db):
    db.execute("INSERT INTO learners VALUES('owner',1)")
    db.execute("INSERT INTO scopes VALUES('personal','PATH')")
    db.execute(
        "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('personal','owner','示例','',1,1)"
    )
    db.execute("INSERT INTO modules VALUES('chapter','personal','示例',1)")
    db.execute("INSERT INTO points VALUES('pt','personal','chapter','示例','概念',1,1)")
    db.execute("""INSERT INTO card_versions(id,scope_id,point_id,kind,stem,options,correct_answer,origin,created_at,created_by)
                  VALUES('v','personal','pt','SHORT','题干','[]','预期','SELF',1,'owner')""")
    db.execute("""INSERT INTO attempts(id,learner_id,scope_id,point_id,card_version,source,issued_at)
                  VALUES('attempt','owner','personal','pt','v','SELF',1)""")
    next_plan = plan(None, "incorrect", END, 0.8)
    db.execute(
        """INSERT INTO answers(attempt_id,answer,result,mastery,threshold,factor,consecutive_success,interval_days,due_at,saved_at)
                  VALUES('attempt','不可见文本','incorrect',0,0.8,218,0,0,?,?)""",
        (next_plan.due_at, END),
    )
    apply(db, db.execute("SELECT * FROM attempts WHERE id='attempt'").fetchone(), next_plan, END)
    db.execute("INSERT INTO libraries VALUES('lib','owner','教材',1)")
    db.execute("INSERT INTO scope_libraries VALUES('personal','lib',1)")
    db.execute(
        "INSERT INTO documents(id,library_id,name,active_version_id,created_at) VALUES('doc','lib','资料','live',1)"
    )
    for i, name in enumerate(("old", "live"), 1):
        db.execute(
            """INSERT INTO document_versions(id,document_id,version_number,name,media_type,created_at,status,allow_ocr)
                      VALUES(?,'doc',?,'资料.txt','text/plain',1,'PROCESSING',0)""",
            (name, i),
        )
        db.execute("INSERT INTO version_originals VALUES (?,?)", (name, name.encode()))
        db.execute(
            """INSERT INTO chunks(id,version_id,ordinal,text,paragraph,end_paragraph,search_id,terms)
                      VALUES(?,?,1,?,1,1,?,?)""",
            (name + "-chunk", name, name, i, name),
        )
        db.execute("UPDATE document_versions SET status='READY' WHERE id=?", (name,))
        if name == "old":
            db.execute("UPDATE document_versions SET status='ARCHIVED' WHERE id=?", (name,))
    db.execute("""INSERT INTO tutor_questions(id,learner_id,scope_id,point_id,topic,question,created_at,version)
                  VALUES('q','owner','personal','pt','示例','示例问题',1,1)""")
    db.execute(
        "INSERT INTO tutor_answers(id,question_id,text,generated_at,model) VALUES('a','q','文本',1,'test')"
    )
    db.execute("""INSERT INTO tutor_citations(id,answer_id,number,library_id,library_name,document_id,version_id,chunk_id,paragraph)
                  VALUES('citation','a',1,'lib','教材','doc','old','old-chunk',1)""")


@pytest.mark.parametrize("iteration", [1, 2])
def test_recovery_validates_iteration_snapshot_fingerprints_and_active_index(tmp_path, iteration):
    first = tmp_path / "m2"
    first.mkdir()
    for directory in MIGRATION_DIRS:
        for sql in directory.glob("*.sql"):
            if int(sql.name[:3]) <= 5:
                copyfile(sql, first / sql.name)
    source = Database(tmp_path / "db.sqlite3")
    assert len(migrate(source, (first,))) == 5
    with source.transaction(write=True) as db:
        _legacy_history(db)
    image = None
    if iteration == 2:
        migrate(source)
        with source.transaction(write=True) as db:
            seed(db)
            answer(db, "s1", "p1", END, "correct")
            mid = mistake(db, "s1", "概念不清", END)
            if db.execute("SELECT 1 FROM schema_migrations WHERE name='011_mistakes.sql'").fetchone():
                # 正式 010、011 装配后还原题图、错题轮次、绑定、订阅和已确认发送账本。
                out = BytesIO()
                Image.new("RGB", (16, 12), "white").save(out, format="PNG")
                image = out.getvalue()
                db.execute(
                    "INSERT INTO mistake_images VALUES ('img','s1','alpha','image/png',?,?)",
                    (image, END),
                )
                db.execute("UPDATE mistakes SET image_id='img', source='PHOTO' WHERE id=?", (mid,))
                db.execute(
                    """INSERT INTO mistake_rounds(mistake_id,ordinal,round,understood_count,opened_at,status)
                              VALUES (?,1,1,0,?,'ACTIVE')""",
                    (mid, END),
                )
                db.execute(
                    "INSERT INTO wechat_bindings VALUES ('test-app','synthetic-user','s1-account',?)",
                    (END,),
                )
                db.execute(
                    """INSERT INTO wechat_subscriptions VALUES ('test-app','s1-account','test-template',0,2,?)""",
                    (END,),
                )
                db.execute(
                    """INSERT INTO wechat_deliveries(id,day,account_id,app_id,template_id,subscription_revision,
                              point_count,status,attempted,created_at,completed_at,outcome)
                              VALUES ('demo','2026-12-30','s1-account','test-app','test-template',1,1,'SENT',1,?,?,'ACCEPTED')""",
                    (END, END),
                )
    folder = daily(source.path, tmp_path / "snapshots")
    manifest = verify(folder)
    assert set(manifest["summary"]["fingerprints"]) == {"answers", "review_rounds", "tutor_citations"}
    meta = folder / METADATA
    assert "不可见文本" not in meta.read_text() and "old-chunk" not in meta.read_text()
    if iteration == 1:
        # 原迭代一的 v1 清单与现有快照文件使用相同格式，缺少新增的计数与核对指纹。
        old = {
            "paths",
            "document_versions",
            "version_originals",
            "chunks",
            "answers",
            "tutor_citations",
            "progress",
            "scheduled",
        }
        manifest["format"] = LEGACY_FORMAT
        manifest["summary"].pop("fingerprints")
        counts = manifest["summary"]["counts"]
        manifest["summary"]["counts"] = {k: v for k, v in counts.items() if k in old}
        meta.write_text(json.dumps(manifest), encoding="utf-8")
        assert verify(folder)["format"] == LEGACY_FORMAT
    restored = Database(tmp_path / "restored.sqlite3")
    with pytest.raises(BackupError, match="迭代不匹配"):
        rehearse(folder, restored.path, iteration=3 - iteration)
    assert not restored.path.exists()
    summary = rehearse(folder, restored.path, iteration=iteration)
    assert summary["activeOnly"]
    assert summary["counts"]["answers"] == summary["counts"]["scheduled"] == iteration
    assert summary["counts"]["tutor_citations"] == 1
    if iteration == 2:
        assert summary["counts"]["course_members"] == 8 and summary["counts"]["mistakes"] == 1
    with restored.transaction() as db:
        assert (
            db.execute("SELECT due_at FROM review_rounds WHERE opened_by='attempt'").fetchone()[0]
            == END + 600000
        )
        assert (
            db.execute("SELECT content FROM version_originals WHERE version_id='old'").fetchone()[0]
            == b"old"
        )
        assert not db.execute("SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH 'old'").fetchall()
        assert (
            db.execute("SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH 'live'").fetchall()[0][0] == 2
        )
        assert db.execute("SELECT chunk_id FROM tutor_citations").fetchone()[0] == "old-chunk"
        if image:
            assert summary["counts"]["wechat_deliveries"] == summary["counts"]["mistake_rounds"] == 1
            assert db.execute("SELECT content FROM mistake_images WHERE id='img'").fetchone()[0] == image
            assert (
                db.execute("SELECT status FROM wechat_deliveries WHERE id='demo'").fetchone()[0]
                == "SENT"
            )
            assert db.execute("SELECT remaining FROM wechat_subscriptions").fetchone()[0] == 0
            assert "synthetic-user" not in meta.read_text()
    assert verify(folder) == manifest
    with pytest.raises(BackupError, match="已存在"):
        rehearse(folder, restored.path, iteration=iteration)
