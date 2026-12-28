"""只接受持久化的原文及位置。检索器提出候选，服务端按当前授权复核。"""

from sqlite3 import Connection, Row

from .context import ApiError, Session
from .versions import require_source, unavailable
from .workspace import require_path


def chunk_view(row: Row) -> dict:
    data = {"chunkId": row["id"], "text": row["text"]}
    for column, key in (("page", "page"), ("paragraph", "paragraph"), ("end_paragraph", "endParagraph")):
        if row[column] is not None:
            data[key] = row[column]
    return data


def locate(db: Connection, learner: str, version_id: str, chunk_id: str) -> dict:
    row = require_source(db, learner, version_id)
    chunk = db.execute(
        """SELECT id,text,page,paragraph,end_paragraph FROM chunks WHERE version_id=? AND id=?""",
        (version_id, chunk_id),
    ).fetchone()
    if not chunk or not (chunk["page"] or chunk["paragraph"]):
        raise unavailable()
    return {
        **chunk_view(chunk),
        "libraryId": row["library_id"],
        "libraryName": row["library_name"],
        "documentId": row["document_id"],
        "name": row["name"],
        "versionId": version_id,
        "versionNumber": row["version_number"],
        "historical": row["status"] == "ARCHIVED",
    }


def eligible(db: Connection, learner: str, scope: str) -> list[str]:
    require_path(db, learner, scope)
    rows = db.execute(
        """SELECT v.id FROM scope_libraries sl
           JOIN libraries l ON l.id=sl.library_id
           JOIN documents d ON d.library_id=l.id
           JOIN document_versions v ON v.id=d.active_version_id AND v.document_id=d.id
           JOIN version_originals o ON o.version_id=v.id
           WHERE sl.scope_id=? AND l.owner_id=? AND v.status='READY'""",
        (scope, learner),
    )
    return [r[0] for r in rows]


def retrieval_failed() -> ApiError:
    return ApiError(503, "RETRIEVAL_UNAVAILABLE", "检索暂不可用。")


def search(session: Session, scope: str, query: str) -> dict:
    with session.transaction() as (db, learner):
        allowed = eligible(db, learner, scope)
    with session.services.database.connection(readonly=True) as db:
        try:
            result = session.services.engine.search(db, query, allowed, limit=4)
        except Exception as exc:
            raise retrieval_failed() from exc
    if result.get("method") not in ("VECTOR", "KEYWORD") or not isinstance(result.get("hits"), list):
        raise retrieval_failed()
    hits: list[dict] = []
    with session.transaction() as (db, learner):
        # 查询期间替换、下架或解除关联的版本全部排除。忽略检索器返回的正文和额外字段。
        valid = set(allowed).intersection(eligible(db, learner, scope))
        seen: set[str] = set()
        left = 4000
        for hit in result["hits"]:
            vid, cid = hit.get("versionId"), hit.get("chunkId")
            if not isinstance(vid, str) or vid not in valid or not isinstance(cid, str) or cid in seen:
                continue
            try:
                entry = locate(db, learner, vid, cid)
            except ApiError as exc:
                if exc.code != "SOURCE_UNAVAILABLE":
                    raise
                continue
            if (
                hit.get("libraryId") != entry["libraryId"]
                or hit.get("documentId") != entry["documentId"]
            ):
                continue
            seen.add(cid)
            entry["text"] = entry["text"][:left]
            left -= len(entry["text"])
            hits.append(entry)
            if len(hits) == 4 or not left:
                break
    return {"method": result["method"], "hits": hits}
