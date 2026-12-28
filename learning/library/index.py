"""由调用方控制同一数据库事务，索引就绪与版本激活一起提交。"""

from functools import lru_cache
from sqlite3 import Connection

import numpy as np

from contracts.materials import Original, Parsed
from learning.providers.embedding import LocalEncoder
from learning.text import tokens


@lru_cache(maxsize=4)
def _planes(dim: int) -> np.ndarray:
    # 8 组各 12 个固定投影方向，查询与重启后的资料使用同一组。
    return np.random.default_rng(314159).standard_normal((96, dim), dtype=np.float32)


def buckets(vector: np.ndarray) -> list[int]:
    bits = (_planes(vector.size) @ vector > 0).reshape((8, 12))
    fingerprints = bits @ (1 << np.arange(12))
    return [int(value) + i * 4096 for i, value in enumerate(fingerprints)]


def store(db: Connection, original: Original, parsed: Parsed) -> None:
    if not db.in_transaction:
        raise RuntimeError("片段写入必须与候选切换使用同一事务。")
    if parsed.status not in {"PENDING_INDEX", "READY"}:
        return
    if (
        not parsed.chunks
        or not db.execute(
            """SELECT 1 FROM document_versions v JOIN documents d ON v.document_id=d.id
           WHERE d.library_id=? AND d.id=? AND d.latest_candidate_id=v.id AND v.id=?
             AND v.status IN ('PROCESSING','PENDING_INDEX') AND d.active_version_id IS NOT v.id""",
            (original.library_id, original.document_id, original.version_id),
        ).fetchone()
    ):
        raise ValueError("只能为当前待处理的候选版本写入索引。")
    db.execute("DELETE FROM chunks WHERE version_id=?", (original.version_id,))
    key = db.execute("SELECT coalesce(max(search_id), 0) FROM chunks").fetchone()[0]
    for n, chunk in enumerate(parsed.chunks, start=1):
        if parsed.status == "READY" and (not chunk.vector or not chunk.encoder):
            raise ValueError("索引就绪时每个片段都必须有向量。")
        db.execute(
            """INSERT INTO chunks(id,version_id,ordinal,text,page,paragraph,end_paragraph,
                                   vector,encoder,search_id,terms,remote_safe)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                chunk.chunk_id,
                original.version_id,
                n,
                chunk.text,
                chunk.page,
                chunk.paragraph,
                chunk.end_paragraph,
                chunk.vector,
                chunk.encoder,
                key + n,
                " ".join(tokens(chunk.text, document=True)),
                int(chunk.remote_safe),
            ),
        )
        if chunk.vector and chunk.encoder != LocalEncoder.name:
            db.executemany(
                "INSERT INTO chunk_bands(bucket,chunk_id) VALUES(?,?)",
                ((b, chunk.chunk_id) for b in buckets(np.frombuffer(chunk.vector, dtype="<f4"))),
            )
