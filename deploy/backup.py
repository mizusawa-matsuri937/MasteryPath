"""SQLite 在线全备与恢复。数据、原件、索引和引用使用同一一致性快照。"""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from server.db import ROOT, Database

BEIJING = timezone(timedelta(hours=8))
BACKUP = "snapshot.sqlite3"
METADATA = "metadata.json"
LEGACY_FORMAT = "masterypath/full/v1"
FORMAT = "masterypath/full/v2"


class BackupError(Exception):
    """拒绝损坏、未受管理或可能覆盖在用数据库的操作。"""


def _digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _row_digest(db: sqlite3.Connection, sql: str) -> str:
    """按稳定主键逐行核对，不在明文清单中写身份、答案、原文或具体排期。"""
    digest = hashlib.sha256()
    for row in db.execute(sql):
        digest.update((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8"))
    return digest.hexdigest()


def _summary(path: Path, *, legacy: bool = False) -> dict:
    # 只对已封存、没有 WAL 依赖的快照使用 immutable。
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("数据库完整性检查失败。")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("数据库外键检查失败。")
        schema = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if not {"schema_migrations", "paths", "document_versions", "version_originals"} <= schema:
            raise BackupError("文件不是已初始化的 MasteryPath 数据库。")
        tracked = [
            "paths",
            "document_versions",
            "version_originals",
            "chunks",
            "answers",
            "tutor_citations",
            "progress",
        ]
        if not legacy:
            tracked.extend(
                (
                    "learners",
                    "attempts",
                    "review_rounds",
                    "review_reschedules",
                    "card_versions",
                    "tutor_questions",
                    "tutor_answers",
                    "coach_runs",
                    "coach_steps",
                    "accounts",
                    "teacher_applications",
                    "notifications",
                    "audit_events",
                    "courses",
                    "course_members",
                    "membership_history",
                    "course_libraries",
                    "system_settings",
                    "bank_versions",
                    "assignments",
                    "assignment_cards",
                    "assignment_extensions",
                    "wechat_bindings",
                    "wechat_subscriptions",
                    "wechat_deliveries",
                    "mistakes",
                    "mistake_images",
                    "mistake_revisions",
                    "mistake_rounds",
                )
            )
        counts = {
            name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in tracked
            if name in schema
        }
        if "review_rounds" in schema:
            counts["scheduled"] = db.execute(
                "SELECT count(*) FROM review_rounds WHERE status='SCHEDULED'"
            ).fetchone()[0]
        if counts["document_versions"] != counts["version_originals"]:
            raise BackupError("资料版本缺少对应原件。")
        if "chunks" in schema:
            invalid = db.execute(
                """SELECT 1 FROM chunks c JOIN document_versions v ON v.id=c.version_id
                   JOIN documents d ON d.id=v.document_id
                   WHERE c.live != (v.status='READY' AND d.active_version_id IS v.id) LIMIT 1"""
            ).fetchone()
            if invalid:
                raise BackupError("在线索引与生效资料版本不一致。")
        summary = {
            "counts": counts,
            "migrations": [r[0] for r in db.execute("SELECT name FROM schema_migrations ORDER BY name")],
        }
        if not legacy:
            checks = {
                "answers": """SELECT sequence,attempt_id,result,mastery,saved_at FROM answers ORDER BY sequence""",
                "review_rounds": """SELECT id,learner_id,scope_id,point_id,opened_by,due_at
                                    FROM review_rounds WHERE status='SCHEDULED' ORDER BY id""",
                "tutor_citations": """SELECT id,answer_id,version_id,chunk_id,page,paragraph,end_paragraph
                                      FROM tutor_citations ORDER BY id""",
            }
            summary["fingerprints"] = {
                name: _row_digest(db, sql) for name, sql in checks.items() if name in schema
            }
        return summary


def verify(snapshot: Path) -> dict:
    snapshot = Path(snapshot)
    source, meta = snapshot / BACKUP, snapshot / METADATA
    if (
        snapshot.is_symlink()
        or not snapshot.is_dir()
        or any(p.is_symlink() or not p.is_file() for p in (source, meta))
    ):
        raise BackupError("请指定含完整原件与校验信息的快照目录。")
    record = json.loads(meta.read_text(encoding="utf-8"))
    if (
        not isinstance(record, dict)
        or record.get("format") not in (FORMAT, LEGACY_FORMAT)
        or record.get("bytes") != source.stat().st_size
        or record.get("sha256") != _digest(source)
    ):
        raise BackupError("快照文件校验不一致，拒绝恢复。")
    if _summary(source, legacy=record["format"] == LEGACY_FORMAT) != record.get("summary"):
        raise BackupError("快照结构或关键统计与清单不一致。")
    return record


def _expire(directory: Path, source_id: str, today: date) -> None:
    """只轮换同源、校验正确、没有其他文件的托管目录，其他目录留给操作者检查。"""
    cutoff = today - timedelta(days=6)
    for folder in directory.glob("full-????-??-??"):
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            stamp = date.fromisoformat(folder.name[5:])
            if stamp >= cutoff or {p.name for p in folder.iterdir()} != {BACKUP, METADATA}:
                continue
            record = verify(folder)
        except (BackupError, ValueError, OSError, sqlite3.Error):
            continue
        if record.get("sourceId") != source_id or record.get("date") != stamp.isoformat():
            continue
        (folder / BACKUP).unlink()
        (folder / METADATA).unlink()
        folder.rmdir()


def daily(database: Path, directory: Path, *, today: date | None = None) -> Path:
    """每日首次成功生成全备，同一天重复执行只核验。失败绝不淘汰已有快照。"""
    source = Path(database).resolve(strict=True)
    folder = Path(directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    source_id = hashlib.sha256(os.fsencode(source)).hexdigest()
    today = today or datetime.now(BEIJING).date()
    final = folder / ("full-" + today.isoformat())
    with (folder / ".masterypath-backup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if final.exists() or final.is_symlink():
            existing = verify(final)
            if existing.get("sourceId") != source_id or existing.get("date") != today.isoformat():
                raise BackupError("该目录存在其他数据库或日期的快照。")
        else:
            with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=folder) as staging:
                tmp = Path(staging)
                database_file = tmp / BACKUP
                database_file.touch(mode=0o600, exist_ok=False)
                with (
                    closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=15)) as live,
                    closing(sqlite3.connect(database_file)) as dest,
                ):
                    live.backup(dest, pages=1024, sleep=0.05)
                    dest.execute("PRAGMA journal_mode=DELETE")
                record = {
                    "format": FORMAT,
                    "date": today.isoformat(),
                    "sourceId": source_id,
                    "createdAt": datetime.now(BEIJING).isoformat(timespec="seconds"),
                    "summary": _summary(database_file),
                    "bytes": database_file.stat().st_size,
                    "sha256": _digest(database_file),
                }
                with (tmp / METADATA).open("x", encoding="utf-8") as output:
                    os.fchmod(output.fileno(), 0o600)
                    json.dump(record, output, ensure_ascii=False, indent=2)
                    output.flush()
                    os.fsync(output.fileno())
                tmp.rename(final)
        _expire(folder, source_id, today)
    return final


def restore(snapshot: Path, destination: Path) -> dict:
    """把校验通过的快照原样恢复到全新路径，不替换当前服务数据库。"""
    record = verify(snapshot)
    target = Path(destination)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(os.path.lexists(str(target) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise BackupError("目标数据库或日志已存在，请使用新的恢复路径。")
    with tempfile.NamedTemporaryFile(prefix=".restore-", dir=target.parent) as tmp:
        with (Path(snapshot) / BACKUP).open("rb") as src:
            shutil.copyfileobj(src, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        if _digest(Path(tmp.name)) != record["sha256"]:
            raise BackupError("快照复制后校验失败。")
        # 同目录原子创建，不会因并发恢复覆盖另一个成功结果。
        os.link(tmp.name, target)
    return record["summary"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("daily", help="生成或复核今日全备，并保留最近七天")
    create.add_argument("--database", type=Path, default=Database().path)
    create.add_argument("--directory", type=Path, default=ROOT / ".local/backups")
    check = actions.add_parser("verify", help="校验完整性和关键统计")
    check.add_argument("--snapshot", type=Path, required=True)
    recover = actions.add_parser("restore", help="恢复至新文件")
    recover.add_argument("--snapshot", type=Path, required=True)
    recover.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "daily":
            result = {"snapshot": str(daily(args.database, args.directory))}
        elif args.action == "verify":
            result = verify(args.snapshot)["summary"]
        else:
            result = restore(args.snapshot, args.destination)
    except BackupError as exc:
        parser.error(str(exc))
    except (OSError, ValueError, sqlite3.Error):
        parser.error("操作失败，请检查数据库、快照、可用空间与目录权限。")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
