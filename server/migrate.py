"""按统一序号应用业务和学习模块的迁移。每次升级全量成功或一并回滚。"""

import hashlib
import re
import sqlite3
from pathlib import Path

from .db import ROOT, Database

MIGRATION_DIRS = (ROOT / "server/migrations", ROOT / "learning/migrations")


def _execute(db: sqlite3.Connection, script: str) -> None:
    # executescript 会先提交未完成事务。按完整语句执行也支持触发器内的分号。
    start = 0
    for i, character in enumerate(script):
        if character == ";" and sqlite3.complete_statement(script[start : i + 1]):
            db.execute(script[start : i + 1])
            start = i + 1
    if script[start:].strip():
        db.execute(script[start:])


def migrate(database: Database, directories: tuple[Path, ...] = MIGRATION_DIRS) -> list[str]:
    files = sorted((p for d in directories for p in d.glob("*.sql")), key=lambda p: p.name)
    if not files or any(not re.fullmatch(r"\d{3}_[\w-]+\.sql", p.name) for p in files):
        raise RuntimeError("缺少数据库迁移或文件名无效。")
    if len({p.name[:3] for p in files}) != len(files):
        raise RuntimeError("数据库迁移序号冲突。")
    database.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        database.path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        pass  # 不改变现有文件的所有权或权限。
    applied = []
    with database.connection() as db:
        db.execute("PRAGMA journal_mode=WAL")
    with database.transaction(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                        name TEXT PRIMARY KEY NOT NULL, digest TEXT NOT NULL)""")
        existing = dict(db.execute("SELECT name, digest FROM schema_migrations ORDER BY name"))
        if list(existing) != [p.name for p in files[: len(existing)]]:
            raise RuntimeError("当前数据库版本与迁移序列不兼容，请使用对应版本或恢复备份。")
        for path in files:
            script = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(script.encode()).hexdigest()
            if path.name in existing:
                if existing[path.name] != digest:
                    raise RuntimeError(f"已应用迁移被修改：{path.name}")
                continue
            _execute(db, script)
            db.execute("INSERT INTO schema_migrations(name,digest) VALUES(?,?)", (path.name, digest))
            applied.append(path.name)
        if applied and db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("升级后外键检查失败。")
    return applied


if __name__ == "__main__":
    result = migrate(Database())
    print("已应用 " + "、".join(result) if result else "数据库结构已是最新。")
