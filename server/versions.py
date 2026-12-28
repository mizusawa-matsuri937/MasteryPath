"""候选版本的短事务。原件落盘后释放写锁，再调用解析器；完成时重新验权和比对候选。"""

from pathlib import Path
from sqlite3 import Connection, Error, Row

from contracts.materials import Chunk, Original, Parsed

from .context import ApiError, Session, denied, identifier, timestamp
from .http import FILE_LIMIT
from .libraries import require_library
from .settings import index_options

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
}


def validate_file(filename: str, content: bytes) -> str:
    if len(content) > FILE_LIMIT:
        raise ApiError(413, "FILE_TOO_LARGE", "文件不能超过 20 MiB。")
    if (
        not content
        or not filename.strip()
        or len(filename) > 255
        or any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in filename)
    ):
        raise ApiError(422, "UNREADABLE_FILE", "无法读取，请检查文件后重传。")
    media = MEDIA_TYPES.get(Path(filename).suffix.lower())
    if not media:
        raise ApiError(422, "UNSUPPORTED_TYPE", "请选择 Markdown、TXT 或 PDF。")
    # 文件名与内容同时校验。浏览器提交的 MIME 仅作提示，不能作为可信类型。
    if media == "application/pdf":
        if b"%PDF-" not in content[:1024]:
            raise ApiError(422, "UNREADABLE_FILE", "PDF 文件头无效，请检查后重传。")
    elif (
        b"\x00" in content and not content.startswith((b"\xff\xfe", b"\xfe\xff"))
    ) or content.startswith(b"%PDF-"):
        raise ApiError(422, "UNREADABLE_FILE", "文件内容与文本格式不符。")
    return media


def document(db: Connection, learner: str, doc_id: str, *, write: bool = False) -> Row:
    row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not row:
        raise denied()
    require_library(db, learner, row["library_id"], write=write)
    return row


def version(db: Connection, learner: str, version_id: str, *, write: bool = False) -> Row:
    row = db.execute(
        """SELECT v.*,d.library_id,d.latest_candidate_id,d.active_version_id,l.name AS library_name
           FROM document_versions v JOIN documents d ON v.document_id=d.id
           JOIN libraries l ON d.library_id=l.id WHERE v.id=?""",
        (version_id,),
    ).fetchone()
    if not row:
        raise denied()
    require_library(db, learner, row["library_id"], write=write)
    return row


def version_view(row: Row) -> dict:
    view = {
        "documentId": row["document_id"],
        "versionId": row["id"],
        "versionNumber": row["version_number"],
        "name": row["name"],
        "status": row["status"],
        "createdAt": timestamp(row["created_at"]),
    }
    for key in ("code", "message"):
        if row[key]:
            view[key] = row[key]
    return view


def unavailable() -> ApiError:
    return ApiError(410, "SOURCE_UNAVAILABLE", "来源不可用。")


def require_source(db: Connection, learner: str, version_id: str) -> Row:
    row = version(db, learner, version_id)
    if (
        row["status"] not in {"READY", "ARCHIVED"}
        or not db.execute("SELECT 1 FROM version_originals WHERE version_id=?", (version_id,)).fetchone()
    ):
        raise unavailable()
    return row


def original_bytes(db: Connection, version_id: str) -> bytes:
    row = db.execute(
        "SELECT content FROM version_originals WHERE version_id=?", (version_id,)
    ).fetchone()
    if not row:
        raise unavailable()
    return row["content"]


def _supersede(db: Connection, candidate: str | None) -> None:
    if candidate:
        db.execute(
            "UPDATE document_versions SET status='SUPERSEDED',code=NULL,message=NULL WHERE id=?",
            (candidate,),
        )


def archive(db: Connection, learner: str, doc_id: str) -> None:
    row = document(db, learner, doc_id, write=True)
    _supersede(db, row["latest_candidate_id"])
    db.execute("UPDATE document_versions SET status='ARCHIVED' WHERE id=?", (row["active_version_id"],))
    db.execute(
        "UPDATE documents SET active_version_id=NULL,latest_candidate_id=NULL WHERE id=?", (doc_id,)
    )


def upload(
    session: Session, library: str, doc_id: str | None, filename: str, content: bytes, allow_ocr: bool
) -> dict:
    media = validate_file(filename, content)
    with session.transaction(write=True) as (db, learner):
        require_library(db, learner, library, write=True)
        now = session.services.clock()
        if doc_id is None:
            doc_id = identifier()
            db.execute(
                "INSERT INTO documents(id,library_id,name,created_at) VALUES (?,?,?,?)",
                (doc_id, library, filename, now),
            )
            number = 1
        else:
            doc = document(db, learner, doc_id, write=True)
            if doc["library_id"] != library:
                raise denied()
            _supersede(db, doc["latest_candidate_id"])
            number = db.execute(
                "SELECT MAX(version_number)+1 FROM document_versions WHERE document_id=?", (doc_id,)
            ).fetchone()[0]
        vid = identifier()
        db.execute(
            """INSERT INTO document_versions
               (id,document_id,version_number,name,media_type,created_at,status,allow_ocr)
               VALUES (?,?,?,?,?,?,'PROCESSING',?)""",
            (vid, doc_id, number, filename, media, now, allow_ocr),
        )
        db.execute("INSERT INTO version_originals(version_id,content) VALUES (?,?)", (vid, content))
        db.execute("UPDATE documents SET latest_candidate_id=? WHERE id=?", (vid, doc_id))
        original = Original(
            library, doc_id, vid, filename, media, content, allow_ocr, **index_options(db)
        )
    return _prepare(session, original, 1)


def stale() -> ApiError:
    return ApiError(409, "STALE_CANDIDATE", "此版本已不再是当前候选，请刷新资料列表。")


def retry(session: Session, version_id: str, allow_ocr: bool) -> dict:
    with session.transaction(write=True) as (db, learner):
        row = version(db, learner, version_id, write=True)
        if row["latest_candidate_id"] != version_id:
            raise stale()
        if row["status"] == "NEEDS_OCR" and not allow_ocr:
            raise ApiError(422, "OCR_REQUIRED", "请先确认扫描件识别。")
        # 已提取正文后只补建索引，避免再次发送扫描页。处理期间保留该状态，宕机也可补建。
        engine = session.services.engine
        pending = None
        if (
            row["status"] == "PENDING_INDEX"
            and hasattr(engine, "pending_chunks")
            and hasattr(engine, "rebuild")
        ):
            pending = engine.pending_chunks(db, version_id)
            if not pending:
                raise unavailable()
        original = Original(
            row["library_id"],
            row["document_id"],
            version_id,
            row["name"],
            row["media_type"],
            original_bytes(db, version_id),
            allow_ocr,
            **index_options(db),
        )
        # 同一版本也可能有两个重试，只有最后一次可以写回。
        generation = row["generation"] + 1
        if pending is not None:
            db.execute("UPDATE document_versions SET generation=? WHERE id=?", (generation, version_id))
        else:
            db.execute(
                """UPDATE document_versions SET generation=?,status='PROCESSING',allow_ocr=?,
                   code=NULL,message=NULL WHERE id=?""",
                (generation, allow_ocr, version_id),
            )
    return _prepare(session, original, generation, pending)


def _prepare(
    session: Session, original: Original, generation: int, pending: list[Chunk] | None = None
) -> dict:
    engine = session.services.engine
    try:
        parsed = engine.rebuild(pending) if pending is not None else engine.prepare(original)
    except (OSError, RuntimeError, ValueError):
        # 外部实现异常不得将异常原文、临时路径或请求内容返回给浏览器。
        if pending is not None:
            parsed = Parsed("PENDING_INDEX", pending, "INDEX_UNAVAILABLE", "向量服务暂不可用，请重试。")
        else:
            parsed = Parsed("FAILED", code="PARSE_FAILED", message="资料处理失败，请重试或重新上传。")
    if parsed.status in ("READY", "PENDING_INDEX") and not parsed.chunks:
        parsed = Parsed("FAILED", code="EMPTY_DOCUMENT", message="没有识别到正文，请检查后重新上传。")
    try:
        return _install(session, original, generation, parsed)
    except (Error, RuntimeError, ValueError) as exc:
        # 先回滚切换，再单独记录失败。即使存储仍不可写，原件与 PROCESSING 仍允许恢复后重试。
        with session.transaction(write=True) as (db, learner):
            version(db, learner, original.version_id, write=True)
            db.execute(
                """UPDATE document_versions SET status='FAILED',code='STORE_FAILED',message=?
                   WHERE id=? AND generation=? AND status='PROCESSING'""",
                ("索引保存失败，原有资料未更改，请重试。", original.version_id, generation),
            )
        raise ApiError(503, "STORE_FAILED", "索引保存失败，请从资料列表重试。") from exc


def _install(session: Session, original: Original, generation: int, parsed: Parsed) -> dict:
    with session.transaction(write=True) as (db, learner):
        vid = original.version_id
        row = version(db, learner, vid, write=True)
        if row["latest_candidate_id"] != vid or row["generation"] != generation:
            raise stale()
        if not db.execute("SELECT 1 FROM version_originals WHERE version_id=?", (vid,)).fetchone():
            raise unavailable()
        if parsed.status in ("READY", "PENDING_INDEX"):
            session.services.engine.store(db, original, parsed)
        if parsed.status == "READY":
            db.execute(
                "UPDATE document_versions SET status='ARCHIVED' WHERE id=?", (row["active_version_id"],)
            )
            db.execute(
                "UPDATE documents SET active_version_id=?,latest_candidate_id=NULL,name=? WHERE id=?",
                (vid, original.filename, original.document_id),
            )
        db.execute(
            "UPDATE document_versions SET status=?,code=?,message=? WHERE id=?",
            (parsed.status, parsed.code, parsed.message, vid),
        )
        return version_view(version(db, learner, vid))
