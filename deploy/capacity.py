"""V3.3 表 4-2 十进制在线容量核对与 SQLite 数据库体积实测。"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

KB_PER_GB = Decimal(1_000_000)
BYTES_PER_KB = Decimal(1_000)
BYTES_PER_MB = Decimal(1_000_000)
BYTES_PER_GB = Decimal(1_000_000_000)

UNIT_SYSTEM = "decimal (1 GB = 1,000 MB = 1,000,000 KB; 1 KB = 1,000 B)"


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    label: str
    terms: int
    weeks: int
    users: int
    courses: int
    account_progress_kb_per_user: int
    course_docs_per_course: int
    course_doc_kb: int
    personal_docs_per_user: int
    personal_doc_kb: int
    chunks_per_doc: int
    chunk_kb: int
    sessions_per_user: int
    session_kb: int
    mistakes_per_user: int
    mistake_image_kb: int
    mistake_text_kb: int
    personal_reports_per_user: int
    personal_report_kb: int
    course_reports_per_course: int
    course_report_kb: int
    audit_logs_kb: int
    overhead_ratio: Decimal = Decimal("0.30")
    backup_retention_days: int = 7


PILOT_SPEC = ScenarioSpec(
    key="pilot",
    label="试点（1 学期 18 周、500 人、10 门课）",
    terms=1,
    weeks=18,
    users=500,
    courses=10,
    account_progress_kb_per_user=200,
    course_docs_per_course=20,
    course_doc_kb=5_000,
    personal_docs_per_user=2,
    personal_doc_kb=2_000,
    chunks_per_doc=50,
    chunk_kb=10,
    sessions_per_user=120,
    session_kb=15,
    mistakes_per_user=40,
    mistake_image_kb=400,
    mistake_text_kb=10,
    personal_reports_per_user=4,
    personal_report_kb=300,
    course_reports_per_course=10,
    course_report_kb=500,
    audit_logs_kb=50_000,
)

THREE_YEAR_SPEC = ScenarioSpec(
    key="threeYear",
    label="三年累计（6 学期、3,000 人、60 门课）",
    terms=6,
    weeks=108,
    users=3_000,
    courses=60,
    account_progress_kb_per_user=600,
    course_docs_per_course=40,
    course_doc_kb=5_000,
    personal_docs_per_user=6,
    personal_doc_kb=2_000,
    chunks_per_doc=50,
    chunk_kb=10,
    sessions_per_user=360,
    session_kb=15,
    mistakes_per_user=120,
    mistake_image_kb=400,
    mistake_text_kb=10,
    personal_reports_per_user=12,
    personal_report_kb=300,
    course_reports_per_course=30,
    course_report_kb=500,
    audit_logs_kb=900_000,
)

# 仅使用固定白名单表名和类别映射，避免拼装不可信标识。
CORE_TABLES: tuple[tuple[str, str], ...] = (
    ("learners", "accountsAndProgress"),
    ("accounts", "accountsAndProgress"),
    ("sessions", "accountsAndProgress"),
    ("account_sessions", "accountsAndProgress"),
    ("teacher_applications", "reportsAndAudit"),
    ("courses", "accountsAndProgress"),
    ("course_members", "accountsAndProgress"),
    ("membership_history", "accountsAndProgress"),
    ("paths", "accountsAndProgress"),
    ("modules", "accountsAndProgress"),
    ("points", "accountsAndProgress"),
    ("progress", "accountsAndProgress"),
    ("review_rounds", "accountsAndProgress"),
    ("review_reschedules", "accountsAndProgress"),
    ("libraries", "originals"),
    ("documents", "originals"),
    ("document_versions", "originals"),
    ("version_originals", "originals"),
    ("chunks", "chunksAndIndex"),
    ("chunk_bands", "chunksAndIndex"),
    ("card_versions", "dialogueAndPractice"),
    ("bank_versions", "dialogueAndPractice"),
    ("assignments", "dialogueAndPractice"),
    ("assignment_cards", "dialogueAndPractice"),
    ("attempts", "dialogueAndPractice"),
    ("answers", "dialogueAndPractice"),
    ("tutor_questions", "dialogueAndPractice"),
    ("tutor_answers", "dialogueAndPractice"),
    ("tutor_citations", "dialogueAndPractice"),
    ("coach_runs", "dialogueAndPractice"),
    ("coach_steps", "dialogueAndPractice"),
    ("mistakes", "mistakesAndImages"),
    ("mistake_images", "mistakesAndImages"),
    ("mistake_revisions", "mistakesAndImages"),
    ("mistake_rounds", "mistakesAndImages"),
    ("audit_events", "reportsAndAudit"),
    ("notifications", "reportsAndAudit"),
    ("learning_reports", "reportsAndAudit"),
    ("wechat_bindings", "reportsAndAudit"),
    ("wechat_subscriptions", "reportsAndAudit"),
    ("wechat_deliveries", "reportsAndAudit"),
    ("system_settings", "reportsAndAudit"),
)


def _round_gb(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round_decimal(value: Decimal, places: str = "0.0001") -> float:
    return float(value.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _kb_to_gb(kb: int | Decimal) -> Decimal:
    return Decimal(kb) / KB_PER_GB


def estimate_scenario(spec: ScenarioSpec) -> dict:
    """按 V3.3 表 4-2 十进制公式计算单个规模场景的容量拆解与 7 天独立全备参考。"""
    accounts_kb = spec.users * spec.account_progress_kb_per_user
    course_docs = spec.courses * spec.course_docs_per_course
    personal_docs = spec.users * spec.personal_docs_per_user
    total_docs = course_docs + personal_docs
    originals_kb = course_docs * spec.course_doc_kb + personal_docs * spec.personal_doc_kb
    chunks_kb = total_docs * spec.chunks_per_doc * spec.chunk_kb
    dialogue_kb = spec.users * spec.sessions_per_user * spec.session_kb
    mistakes_kb = spec.users * spec.mistakes_per_user * (spec.mistake_image_kb + spec.mistake_text_kb)
    reports_kb = (
        spec.users * spec.personal_reports_per_user * spec.personal_report_kb
        + spec.courses * spec.course_reports_per_course * spec.course_report_kb
        + spec.audit_logs_kb
    )

    categories = {
        "accountsAndProgress": {
            "label": "账号与进度",
            "decimalKb": accounts_kb,
            "gb": _round_gb(_kb_to_gb(accounts_kb)),
            "detail": f"{spec.users} 人 × {spec.account_progress_kb_per_user} KB",
        },
        "originals": {
            "label": "资料原件",
            "decimalKb": originals_kb,
            "gb": _round_gb(_kb_to_gb(originals_kb)),
            "detail": (
                f"{spec.courses} 课 × {spec.course_docs_per_course} 份 × {spec.course_doc_kb // 1000} MB + "
                f"{spec.users} 人 × {spec.personal_docs_per_user} 份 × {spec.personal_doc_kb // 1000} MB"
            ),
        },
        "chunksAndIndex": {
            "label": "片段与索引（含向量索引）",
            "decimalKb": chunks_kb,
            "gb": _round_gb(_kb_to_gb(chunks_kb)),
            "detail": f"{total_docs} 份 × {spec.chunks_per_doc} 段 × {spec.chunk_kb} KB",
        },
        "dialogueAndPractice": {
            "label": "对话与练习",
            "decimalKb": dialogue_kb,
            "gb": _round_gb(_kb_to_gb(dialogue_kb)),
            "detail": f"{spec.users} 人 × {spec.sessions_per_user} 次 × {spec.session_kb} KB",
        },
        "mistakesAndImages": {
            "label": "错题及图片",
            "decimalKb": mistakes_kb,
            "gb": _round_gb(_kb_to_gb(mistakes_kb)),
            "detail": (
                f"{spec.users} 人 × {spec.mistakes_per_user} 题 × "
                f"({spec.mistake_image_kb} KB 图像 + {spec.mistake_text_kb} KB 文本)"
            ),
        },
        "reportsAndAudit": {
            "label": "报告与审计",
            "decimalKb": reports_kb,
            "gb": _round_gb(_kb_to_gb(reports_kb)),
            "detail": (
                f"{spec.users} 人 × {spec.personal_reports_per_user} 份 × {spec.personal_report_kb} KB + "
                f"{spec.courses} 课 × {spec.course_reports_per_course} 份 × {spec.course_report_kb} KB + "
                f"日志 {spec.audit_logs_kb // 1000} MB"
            ),
        },
    }

    subtotal_kb = sum(item["decimalKb"] for item in categories.values())
    subtotal_gb = _kb_to_gb(subtotal_kb)
    overhead_gb = subtotal_gb * spec.overhead_ratio
    online_total_gb = subtotal_gb + overhead_gb
    image_800kb_extra_kb = spec.users * spec.mistakes_per_user * (800 - spec.mistake_image_kb)
    image_800kb_extra_gb = _kb_to_gb(image_800kb_extra_kb)

    days = Decimal(spec.backup_retention_days)
    return {
        "key": spec.key,
        "label": spec.label,
        "assumptions": {
            "terms": spec.terms,
            "weeks": spec.weeks,
            "users": spec.users,
            "courses": spec.courses,
            "documents": total_docs,
            "chunksPerDocument": spec.chunks_per_doc,
        },
        "categories": categories,
        "businessSubtotalDecimalKb": subtotal_kb,
        "businessSubtotalGb": _round_gb(subtotal_gb),
        "overheadRatio": float(spec.overhead_ratio),
        "overheadGb": _round_gb(overhead_gb),
        "onlineTotalGb": _round_gb(online_total_gb),
        "sensitivity": {
            "mistakeImageAvg800KbExtraGb": _round_gb(image_800kb_extra_gb),
            "onlineTotalAt800KbImageGb": _round_gb(
                (subtotal_gb + image_800kb_extra_gb) * (Decimal(1) + spec.overhead_ratio)
            ),
        },
        "dailyFullBackup7DayReference": {
            "retentionDays": spec.backup_retention_days,
            "excludedFromOnlineTotal": True,
            "businessBaselineGb": _round_gb(subtotal_gb * days),
            "onlineUpperBoundGb": _round_gb(online_total_gb * days),
            "note": "每日全备应存放在独立受控存储卷，不计入在线盘合计，每学期按实际增长复核。",
        },
    }


def v33_table_4_2() -> dict:
    """复现并校核 V3.3 表 4-2 试点与三年累计容量估算。"""
    return {
        "reference": "MasteryPath SRS V3.3 §4.2 Table 4-2",
        "unitSystem": UNIT_SYSTEM,
        "reviewCadence": "每学期按实际库体积、单图均值与增长趋势复核",
        "scenarios": {
            "pilot": estimate_scenario(PILOT_SPEC),
            "threeYear": estimate_scenario(THREE_YEAR_SPEC),
        },
    }


def _row_payload_expr(db: sqlite3.Connection, table: str) -> str:
    cols = [row[1] for row in db.execute(f'PRAGMA table_info("{table}")').fetchall()]
    if not cols:
        return "0"
    parts = [f'coalesce(length(CAST("{col.replace(chr(34), chr(34) * 2)}" AS BLOB)), 0)' for col in cols]
    return " + ".join(parts)


def inspect_database(database: Path) -> dict:
    """只读统计目标 SQLite 数据库磁盘字节、逻辑页体积、核心表行数与估算单条均值（脱敏）。"""
    path = Path(database)
    if path.is_symlink() or not path.is_file():
        raise ValueError("数据库文件不存在或不是普通文件。")
    resolved = path.resolve(strict=True)
    wal_path = Path(f"{resolved}-wal")
    shm_path = Path(f"{resolved}-shm")
    main_bytes = resolved.stat().st_size
    wal_bytes = wal_path.stat().st_size if wal_path.is_file() and not wal_path.is_symlink() else 0
    shm_bytes = shm_path.stat().st_size if shm_path.is_file() and not shm_path.is_symlink() else 0
    total_disk_bytes = main_bytes + wal_bytes + shm_bytes

    with closing(sqlite3.connect(resolved.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(db.execute("PRAGMA page_count").fetchone()[0])
        freelist_count = int(db.execute("PRAGMA freelist_count").fetchone()[0])
        existing_tables = {
            row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        }
        migrations = []
        if "schema_migrations" in existing_tables:
            migrations = [
                row[0] for row in db.execute("SELECT name FROM schema_migrations ORDER BY name")
            ]

        tables: dict[str, dict] = {}
        categories: dict[str, dict] = {}
        for table, category in CORE_TABLES:
            if table not in existing_tables:
                continue
            expr = _row_payload_expr(db, table)
            count, payload = db.execute(
                f'SELECT count(*), coalesce(sum({expr}), 0) FROM "{table}"'
            ).fetchone()
            rows = int(count)
            payload_bytes = int(payload)
            avg_bytes = round(payload_bytes / rows, 2) if rows else None
            avg_kb = _round_decimal(Decimal(payload_bytes) / Decimal(rows) / BYTES_PER_KB) if rows else None
            tables[table] = {
                "category": category,
                "rows": rows,
                "estimatedPayloadBytes": payload_bytes,
                "estimatedAvgRowBytes": avg_bytes,
                "estimatedAvgRowDecimalKb": avg_kb,
            }
            bucket = categories.setdefault(
                category, {"rows": 0, "estimatedPayloadBytes": 0, "tables": []}
            )
            bucket["rows"] += rows
            bucket["estimatedPayloadBytes"] += payload_bytes
            bucket["tables"].append(table)

        for bucket in categories.values():
            bucket["estimatedPayloadDecimalKb"] = _round_decimal(
                Decimal(bucket["estimatedPayloadBytes"]) / BYTES_PER_KB
            )

        blob_averages: dict[str, dict | None] = {}
        for table, column, key in (
            ("version_originals", "content", "originalDocument"),
            ("mistake_images", "content", "mistakeImage"),
            ("chunks", "text", "chunkText"),
        ):
            if table in existing_tables:
                count, total = db.execute(
                    f'SELECT count(*), coalesce(sum(length(CAST("{column}" AS BLOB))), 0) FROM "{table}"'
                ).fetchone()
                rows = int(count)
                total_bytes = int(total)
                blob_averages[key] = {
                    "rows": rows,
                    "totalBytes": total_bytes,
                    "avgBytes": round(total_bytes / rows, 2) if rows else None,
                    "avgDecimalKb": (
                        _round_decimal(Decimal(total_bytes) / Decimal(rows) / BYTES_PER_KB)
                        if rows
                        else None
                    ),
                }
            else:
                blob_averages[key] = None

    allocated_bytes = page_size * page_count
    used_page_bytes = page_size * max(0, page_count - freelist_count)
    return {
        "databaseFile": path.name,
        "unitSystem": UNIT_SYSTEM,
        "migrationsCount": len(migrations),
        "storageBytes": {
            "mainBytes": main_bytes,
            "walBytes": wal_bytes,
            "shmBytes": shm_bytes,
            "totalDiskBytes": total_disk_bytes,
            "totalDiskDecimalMb": _round_decimal(Decimal(total_disk_bytes) / BYTES_PER_MB),
            "totalDiskDecimalGb": _round_decimal(
                Decimal(total_disk_bytes) / BYTES_PER_GB, places="0.000001"
            ),
            "pageSize": page_size,
            "pageCount": page_count,
            "freelistCount": freelist_count,
            "allocatedPageBytes": allocated_bytes,
            "usedPageBytes": used_page_bytes,
        },
        "blobAverages": blob_averages,
        "categories": categories,
        "tables": tables,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        help="可选：指定 SQLite 数据库路径，附带脱敏实测体积与核心表统计",
    )
    parser.add_argument(
        "--indent",
        type=int,
        default=2,
        help="JSON 缩进空格数，默认 2",
    )
    args = parser.parse_args()
    report = v33_table_4_2()
    if args.database is not None:
        try:
            report["measured"] = inspect_database(args.database)
        except (ValueError, OSError, sqlite3.Error) as exc:
            parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=args.indent))


if __name__ == "__main__":
    main()
