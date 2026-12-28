"""S4 资料入口。服务层负责决定权限范围以及候选激活时机。"""

from sqlite3 import Connection

from contracts.materials import Original, Parsed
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

    def store(self, db: Connection, original: Original, parsed: Parsed) -> None:
        index.store(db, original, parsed)

    def search(self, db: Connection, query: str, allowed_version_ids: list[str], limit: int = 4) -> dict:
        return retrieval.search(db, self.encoder, query, allowed_version_ids, limit)


def create_engine(*, encoder: Encoder | None = None, ocr: Ocr | None = None) -> Engine:
    return Engine(encoder if encoder is not None else create_encoder(), ocr)
