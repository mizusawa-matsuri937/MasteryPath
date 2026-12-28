"""独测复刻 S4 最小上游契约；不安装到业务的迁移目录。"""

import sqlite3
from pathlib import Path

from contracts.materials import Original, Parsed
from learning.library.index import store

ROOT = Path(__file__).resolve().parents[2]
TABLES = """
CREATE TABLE documents(id TEXT PRIMARY KEY, library_id TEXT, active_version_id TEXT, latest_candidate_id TEXT);
CREATE TABLE document_versions(id TEXT PRIMARY KEY,document_id TEXT,name TEXT,status TEXT,version_number INTEGER);
CREATE TABLE version_originals(version_id TEXT PRIMARY KEY,content BLOB);
"""


def connect(path=":memory:"):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(TABLES)
    db.executescript((ROOT / "learning/migrations/002_materials.sql").read_text(encoding="utf-8"))
    return db


def register(db, original: Original, parsed: Parsed):
    vid, doc = original.version_id, original.document_id
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO documents VALUES(?,?,NULL,NULL)", (doc, original.library_id))
        db.execute("UPDATE documents SET latest_candidate_id=? WHERE id=?", (vid, doc))
        db.execute(
            """INSERT INTO document_versions VALUES(?,?,?,'PROCESSING',
               (SELECT count(*)+1 FROM document_versions WHERE document_id=?))
               ON CONFLICT(id) DO UPDATE SET status='PROCESSING'""",
            (vid, doc, original.filename, doc),
        )
        db.execute("INSERT OR IGNORE INTO version_originals VALUES(?,?)", (vid, original.content))
        store(db, original, parsed)
        if parsed.status == "READY":
            db.execute(
                "UPDATE document_versions SET status='ARCHIVED' WHERE document_id=? AND status='READY'",
                (doc,),
            )
            db.execute("UPDATE documents SET active_version_id=? WHERE id=?", (vid, doc))
        db.execute("UPDATE document_versions SET status=? WHERE id=?", (parsed.status, vid))
