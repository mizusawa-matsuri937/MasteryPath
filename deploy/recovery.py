"""在新路径演练迭代一、二的恢复。既有数据库、备份原件与当前服务均不改变。"""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .backup import BACKUP, BackupError, _summary, restore, verify


def rehearse(snapshot: Path, destination: Path, *, iteration: int) -> dict:
    record = verify(snapshot)
    versions = {int(name[:3]) for name in record["summary"]["migrations"]}
    # 迭代二从 M3 账号、课程与作业开始。若备份包含 M4，必须连同 010、011 恢复。
    if iteration == 1:
        compatible = versions == set(range(1, 6))
    elif iteration == 2:
        compatible = set(range(1, 10)) <= versions and ((10 in versions) == (11 in versions))
    else:
        compatible = False
    if not compatible:
        raise BackupError("备份与所选迭代不匹配，请检查迁移清单。")
    expected = _summary(snapshot / BACKUP)
    required = {"answers", "review_rounds", "tutor_citations"}
    if iteration == 2:
        required.update(("accounts", "assignments", "course_members", "system_settings", "audit_events"))
        if 11 in versions:
            required.update(
                (
                    "mistakes",
                    "mistake_images",
                    "mistake_revisions",
                    "mistake_rounds",
                    "wechat_bindings",
                    "wechat_deliveries",
                    "wechat_subscriptions",
                )
            )
    if not required.issubset(expected["counts"]):
        raise BackupError("快照缺少迭代所需业务表。")
    restore(snapshot, destination)
    with closing(sqlite3.connect(destination)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO chunk_fts(chunk_fts) VALUES('rebuild')")
        # rank=1 要求倒排索引与 online_terms 外部内容完全一致。
        db.execute("INSERT INTO chunk_fts(chunk_fts,rank) VALUES('integrity-check',1)")
        hidden = db.execute("""SELECT 1 FROM online_terms t JOIN chunks c ON t.search_id=c.search_id
                             JOIN document_versions v ON c.version_id=v.id
                             JOIN documents d ON v.document_id=d.id
                             WHERE v.status!='READY' OR d.active_version_id IS NOT v.id LIMIT 1""").fetchone()
        if hidden:
            raise BackupError("重建后的索引包含下架版本。")
    restored = _summary(destination)
    if restored != expected:
        raise BackupError("恢复后的业务计数、最新排期或历史引用不一致。")
    return {
        "iteration": iteration,
        "migrations": restored["migrations"],
        "counts": restored["counts"],
        "verified": sorted(restored["fingerprints"]),
        "activeOnly": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iteration", required=True, type=int, choices=(1, 2))
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = rehearse(args.snapshot, args.destination, iteration=args.iteration)
    except BackupError as exc:
        parser.error(str(exc))
    except (OSError, sqlite3.Error, ValueError):
        parser.error("恢复失败，请保留原快照并核查新路径与存储环境。")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
