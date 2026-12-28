"""FTS5 召回词项候选，向量余弦排序。每一条 SQL 都限定生效版本与原件。"""

import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from time import monotonic

import numpy as np

from learning.providers.embedding import Encoder, LocalEncoder
from learning.providers.remote import ProviderError
from learning.text import terms

from .index import buckets

_QUERY_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mp-query")
_CAPACITY = BoundedSemaphore(4)
_FIELDS = """
    c.id AS chunkId, c.version_id AS versionId, c.text, c.page, c.paragraph,
    c.end_paragraph AS endParagraph, v.document_id AS documentId, d.library_id AS libraryId
"""
_JOINS = """
    JOIN document_versions v ON c.version_id=v.id
    JOIN documents d ON v.document_id=d.id
    JOIN version_originals o ON o.version_id=v.id
"""
_SCOPE = """
    c.version_id IN (SELECT value FROM json_each(:allowed)) AND c.live=1
    AND v.status='READY' AND d.active_version_id=v.id
"""
_ONLINE = """
    SELECT 1 FROM document_versions v JOIN documents d ON d.id=v.document_id
    JOIN version_originals o ON o.version_id=v.id
    WHERE v.id IN (SELECT value FROM json_each(:allowed))
      AND v.status='READY' AND d.active_version_id=v.id LIMIT 1
"""
_LEXICAL = f"""
    SELECT {_FIELDS},c.vector,c.encoder FROM chunk_fts
    CROSS JOIN chunks c ON c.search_id=chunk_fts.rowid {_JOINS}
    WHERE chunk_fts MATCH :query AND {_SCOPE}
    ORDER BY rank LIMIT 128
"""
_DENSE_SMALL = f"""
    SELECT {_FIELDS},c.vector,c.encoder FROM chunks c {_JOINS}
    WHERE {_SCOPE} AND c.encoder=:encoder LIMIT 257
"""
_DENSE_LARGE = f"""
    SELECT {_FIELDS},c.vector,c.encoder FROM chunk_bands b
    CROSS JOIN chunks c ON b.chunk_id=c.id {_JOINS}
    WHERE b.bucket IN (SELECT value FROM json_each(:bands)) AND {_SCOPE}
      AND c.encoder=:encoder GROUP BY c.id ORDER BY count(*) DESC LIMIT 256
"""
_RESULT_FIELDS = (
    "libraryId",
    "documentId",
    "versionId",
    "chunkId",
    "page",
    "paragraph",
    "endParagraph",
    "text",
)


def _public(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in _RESULT_FIELDS if row[key] is not None}


def resolve_reference(
    db: sqlite3.Connection, reference: dict, allowed_version_ids: list[str], *, historical: bool = False
) -> dict | None:
    """调用方先验所属问答与作业权限；允许回看历史时也不接受任意候选或错位片段。"""
    if reference.get("versionId") not in allowed_version_ids:
        return None
    row = db.execute(
        f"""SELECT {_FIELDS},v.name,v.version_number AS versionNumber,v.status,c.remote_safe
            FROM chunks c {_JOINS}
            WHERE c.id=? AND c.version_id=? AND d.id=?
              AND ((v.status='READY' AND d.active_version_id=v.id AND c.live=1)
                   OR (? AND v.status='ARCHIVED'))""",
        (reference.get("chunkId"), reference.get("versionId"), reference.get("documentId"), historical),
    ).fetchone()
    if row is None or any(row[k] != reference[k] for k in _RESULT_FIELDS if k in reference):
        return None
    return {
        **_public(row),
        "name": row["name"],
        "versionNumber": row["versionNumber"],
        "historical": row["status"] == "ARCHIVED",
        "remoteSafe": bool(row["remote_safe"]),
    }


def verify_markers(
    db: sqlite3.Connection, hits: list[dict], markers: list[int], allowed_version_ids: list[str]
) -> dict[int, dict]:
    """模型只能选择本次命中的序号，不能自报版本、位置或片段内容。"""
    result = {}
    for number in markers:
        if type(number) is int and 1 <= number <= min(len(hits), 4) and number not in result:
            item = resolve_reference(db, hits[number - 1], allowed_version_ids)
            if item is not None:
                result[number] = item
    return result


def _query_vector(encoder: Encoder, query: str, deadline: float) -> np.ndarray:
    # HTTP 读取超时只限制两次收包之间的间隔。另设整个向量调用的截止时间与并发上限。
    if not _CAPACITY.acquire(blocking=False):
        raise ProviderError("QUERY_BUSY")
    try:
        task = _QUERY_POOL.submit(encoder.encode, [query], max(0.01, deadline - monotonic()))
    except RuntimeError:
        _CAPACITY.release()
        raise ProviderError("QUERY_BUSY") from None
    task.add_done_callback(lambda _: _CAPACITY.release())
    return task.result(timeout=max(0, deadline - monotonic()))[0]


def _keyword(db: sqlite3.Connection, params: dict) -> list[sqlite3.Row]:
    return db.execute(_LEXICAL, params).fetchall() if params["query"] else []


def _rank(
    db: sqlite3.Connection, params: dict, encoder: Encoder, vector: np.ndarray
) -> list[sqlite3.Row]:
    lexical = _keyword(db, params)
    candidates = {row["chunkId"]: row for row in lexical}
    if any(row["encoder"] != encoder.name for row in lexical):
        raise ProviderError("INDEX_MISMATCH")
    if encoder.name != LocalEncoder.name:
        # 小范围逐条精排，大范围仅将分桶候选与 FTS 命中送入 Python。
        dense = db.execute(_DENSE_SMALL, params).fetchall()
        if len(dense) > 256:
            dense = db.execute(_DENSE_LARGE, {**params, "bands": json.dumps(buckets(vector))}).fetchall()
        candidates.update((row["chunkId"], row) for row in dense)
    threshold = float(os.getenv("MP_EMBED_MIN_SCORE", "0.58"))
    if not 0 <= threshold <= 1:
        raise ProviderError("INVALID_THRESHOLD")
    scored = []
    for index, row in enumerate(candidates.values()):
        stored = np.frombuffer(row["vector"], dtype="<f4")
        score = float(stored @ vector)
        if not np.isfinite(score):
            raise ProviderError("INVALID_VECTOR")
        if index < len(lexical):
            # 精确词项命中可保留单字及罕见术语；排名高的关键词轻微加权。
            score += 0.08 * 10 / (index + 10)
        elif score < threshold:
            continue
        scored.append((score, row))
    return [r for _, r in sorted(scored, key=lambda pair: -pair[0])]


def search(
    db: sqlite3.Connection,
    encoder: Encoder,
    query: str,
    allowed: list[str],
    limit: int = 4,
    *,
    budget: float = 2.0,
) -> dict:
    params = {
        "allowed": json.dumps(list(dict.fromkeys(allowed))),
        "query": " OR ".join(f'"{word}"' for word in terms(query)),
        "encoder": encoder.name,
    }
    # 先交集再请求模型，没有可读的生效版本时无需传出问题。
    if not allowed or limit <= 0 or not query.strip():
        return {"method": "VECTOR", "hits": []}
    try:
        if not db.execute(_ONLINE, params).fetchone():
            return {"method": "VECTOR", "hits": []}
        deadline = monotonic() + min(2.0, budget)
        try:
            vector = _query_vector(encoder, query, deadline)
            db.set_progress_handler(lambda: int(monotonic() > deadline), 2000)
            try:
                rows = _rank(db, params, encoder, vector)
            finally:
                db.set_progress_handler(None, 0)
            if monotonic() > deadline:
                raise TimeoutError
            method = "VECTOR"
        except (OSError, ProviderError, RuntimeError, sqlite3.Error, ValueError, TypeError, IndexError):
            rows = _keyword(db, params)
            method = "KEYWORD"
        hits = []
        remaining = 4000
        for row in rows:
            if len(row["text"]) <= remaining:
                hits.append(_public(row))
                remaining -= len(row["text"])
            if len(hits) >= min(limit, 4) or not remaining:
                break
        return {"method": method, "hits": hits}
    except sqlite3.Error:
        return {"code": "RETRIEVAL_UNAVAILABLE"}
