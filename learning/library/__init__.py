"""S4 资料入口。服务层负责决定权限范围以及候选激活时机。"""

from sqlite3 import Connection

from contracts.materials import Chunk, Original, Parsed
from learning.providers.embedding import Encoder, create_encoder
from learning.providers.ocr import Ocr

from . import extraction, index, retrieval
from .retrieval import resolve_reference, verify_markers

__all__ = ["create_engine", "resolve_reference", "verify_markers"]


class Engine:
    def __init__(self, encoder: Encoder, ocr: Ocr | None = None):
        self.encoder = encoder
        self.ocr = ocr

    def prepare(self, original: Original) -> Parsed:
        return extraction.prepare(original, self.encoder, self.ocr)

    def pending_chunks(self, db: Connection, version_id: str) -> list[Chunk]:
        """调用者先核验写权限，在将待建版本转回处理状态之前读取。"""
        rows = db.execute(
            """SELECT c.id,c.text,c.page,c.paragraph,c.end_paragraph,c.remote_safe
               FROM chunks c JOIN document_versions v ON c.version_id=v.id
               JOIN documents d ON d.id=v.document_id AND d.latest_candidate_id=v.id
               WHERE v.id=? AND v.status='PENDING_INDEX' AND c.live=0 ORDER BY c.ordinal""",
            (version_id,),
        )
        return [
            Chunk(
                row["id"],
                row["text"],
                row["page"],
                row["paragraph"],
                row["end_paragraph"],
                remote_safe=bool(row["remote_safe"]),
            )
            for row in rows
        ]

    def rebuild(self, chunks: list[Chunk]) -> Parsed:
        """仅在候选索引待建时使用保存的正文和全篇隐私检查结果，不重发 OCR。"""
        return extraction.rebuild(chunks, self.encoder)

    def store(self, db: Connection, original: Original, parsed: Parsed) -> None:
        index.store(db, original, parsed)

    def search(self, db: Connection, query: str, allowed_version_ids: list[str], limit: int = 4) -> dict:
        return retrieval.search(db, self.encoder, query, allowed_version_ids, limit)


def create_engine(*, encoder: Encoder | None = None, ocr: Ocr | None = None) -> Engine:
    return Engine(encoder if encoder is not None else create_encoder(), ocr)
