"""只接受持久化的原文及位置。检索器提出候选，服务端按当前授权复核。"""

from sqlite3 import Connection, Row

from .assessment.access import course_policy, require_scope
from .context import ApiError, Session, system_time
from .courses import require_course
from .libraries import course_for_library
from .versions import require_source, unavailable


def chunk_view(row: Row) -> dict:
    data = {"chunkId": row["id"], "text": row["text"]}
    for column, key in (("page", "page"), ("paragraph", "paragraph"), ("end_paragraph", "endParagraph")):
        if row[column] is not None:
            data[key] = row[column]
    return data


def readable_source(db: Connection, learner: str, version_id: str, now: int | None = None) -> Row:
    row = require_source(db, learner, version_id)
    course = course_for_library(db, row["library_id"])
    if course and require_course(db, learner, course) == "STUDENT":
        course_policy().require_material(db, learner, version_id, system_time() if now is None else now)
    return row


def locate(db: Connection, learner: str, version_id: str, chunk_id: str, now: int | None = None) -> dict:
    row = readable_source(db, learner, version_id, now)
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


def eligible(db: Connection, learner: str, scope: str, now: int | None = None) -> list[str]:
    kind = require_scope(db, learner, scope)
    if kind == "COURSE":
        versions = [
            row[0]
            for row in db.execute(
                """SELECT v.id FROM course_libraries cl JOIN scope_libraries sl
               ON sl.library_id=cl.library_id AND sl.scope_id=cl.course_id
               JOIN documents d ON d.library_id=sl.library_id
               JOIN document_versions v ON v.id=d.active_version_id AND v.document_id=d.id
               JOIN version_originals o ON o.version_id=v.id
               WHERE cl.course_id=? AND v.status='READY'""",
                (scope,),
            )
        ]
        if require_course(db, learner, scope) == "STUDENT":
            return course_policy().filter_materials(
                db, learner, versions, system_time() if now is None else now
            )
        return versions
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


def search(session: Session, scope: str, query: str, *, standalone: bool = False) -> dict:
    with session.transaction() as (db, learner):
        now = session.services.clock()
        if (
            standalone
            and require_scope(db, learner, scope) == "COURSE"
            and require_course(db, learner, scope) == "STUDENT"
            and course_policy().protected_text(db, learner, scope, query, now)
        ):
            raise ApiError(403, "ANSWER_RESTRICTED", "暂时不能检索未开放的作业题目或答案。")
        allowed = eligible(db, learner, scope, now)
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
        now = session.services.clock()
        valid = set(allowed).intersection(eligible(db, learner, scope, now))
        seen: set[str] = set()
        left = 4000
        for hit in result["hits"]:
            vid, cid = hit.get("versionId"), hit.get("chunkId")
            if not isinstance(vid, str) or vid not in valid or not isinstance(cid, str) or cid in seen:
                continue
            try:
                entry = locate(db, learner, vid, cid, now)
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
