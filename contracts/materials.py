"""资料处理边界。调用方传入已认证范围，索引不能扩大可读集合。"""
from dataclasses import dataclass, field
from sqlite3 import Connection
from typing import Literal, Protocol


@dataclass(frozen=True)
class Original:
    library_id: str
    document_id: str
    version_id: str
    filename: str
    media_type: str
    content: bytes
    allow_ocr: bool = False
    chunk_size: int = 800
    overlap: int = 80


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    page: int | None = None
    paragraph: int | None = None
    end_paragraph: int | None = None
    vector: bytes | None = None
    # 检索器记录计算向量使用的模型及编码版本，补建或更换模型时核对。
    encoder: str | None = None
    # 只在整份正文（含跨页拼接）无需脱敏时为真，不能对孤立片段重新推断。
    remote_safe: bool = False


@dataclass(frozen=True)
class Parsed:
    status: Literal["READY", "FAILED", "PENDING_INDEX", "NEEDS_OCR"]
    chunks: list[Chunk] = field(default_factory=list)
    code: str | None = None
    message: str | None = None


class LibraryEngine(Protocol):
    def prepare(self, original: Original) -> Parsed:
        """解析和向量化均在写事务之外完成。"""
        ...

    def store(self, db: Connection, original: Original, parsed: Parsed) -> None:
        """调用方拥有事务和候选锁。只保存片段及索引，不切换版本、不提交。"""
        ...

    def search(self, db: Connection, query: str, allowed_version_ids: list[str], limit: int = 4) -> dict:
        """返回 method 与 hits，检索失败返回 code=RETRIEVAL_UNAVAILABLE。"""
        ...
