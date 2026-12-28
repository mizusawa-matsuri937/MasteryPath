"""资料上传、版本切换、原件及片段回查。"""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from . import retrieval, versions
from .context import ApiError, Current, denied
from .http import FILE_LIMIT
from .inputs import RetryInput, SearchInput
from .libraries import require_library

router = APIRouter()


@router.get("/libraries/{library}/documents")
def documents(library: str, session: Current):
    with session.transaction() as (db, learner):
        require_library(db, learner, library)
        rows = db.execute(
            """SELECT d.id AS doc_id,d.name AS doc_name,d.active_version_id,
                      active.version_number AS active_number,candidate.*
               FROM documents d
               LEFT JOIN document_versions active ON active.id=d.active_version_id
               LEFT JOIN document_versions candidate ON candidate.id=d.latest_candidate_id
               WHERE d.library_id=? ORDER BY d.created_at DESC,d.rowid DESC""",
            (library,),
        )
        return {
            "items": [
                {
                    "documentId": row["doc_id"],
                    "name": row["doc_name"],
                    "activeVersionId": row["active_version_id"],
                    "activeVersionNumber": row["active_number"],
                    "candidate": versions.version_view(row) if row["id"] is not None else None,
                }
                for row in rows
            ]
        }


@router.post("/libraries/{library}/documents", status_code=201)
async def upload_document(
    library: str,
    session: Current,
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File()],
    documentId: Annotated[str | None, Form(max_length=128)] = None,
    allowOcr: Annotated[str, Form()] = "false",
):
    data = await request.form()
    if (
        set(data) - {"file", "documentId", "allowOcr"}
        or len(data.multi_items()) != len(data)
        or allowOcr not in ("true", "false")
        or ("documentId" in data and not documentId)
    ):
        raise ApiError(422, "INVALID_INPUT", "请检查上传字段和目标资料。")
    content = await file.read(FILE_LIMIT + 1)
    result = await run_in_threadpool(
        versions.upload, session, library, documentId, file.filename or "", content, allowOcr == "true"
    )
    if result["status"] in ("PROCESSING", "NEEDS_OCR", "PENDING_INDEX"):
        response.status_code = 202
    return result


@router.get("/documents/{document_id}/versions")
def version_list(document_id: str, session: Current):
    with session.transaction() as (db, learner):
        versions.document(db, learner, document_id)
        rows = db.execute(
            "SELECT * FROM document_versions WHERE document_id=? ORDER BY version_number DESC",
            (document_id,),
        )
        return {"items": [versions.version_view(row) for row in rows]}


@router.get("/documents/{document_id}/versions/{version_id}")
def version_info(document_id: str, version_id: str, session: Current):
    with session.transaction() as (db, learner):
        row = versions.version(db, learner, version_id)
        if row["document_id"] != document_id:
            raise denied()
        return versions.version_view(row)


@router.post("/documents/{document_id}/archive", status_code=204)
def archive_document(document_id: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        versions.archive(db, learner, document_id)
    return Response(status_code=204)


@router.post("/versions/{version_id}/retry")
def retry_version(version_id: str, session: Current, data: RetryInput | None = None):
    return versions.retry(session, version_id, data.allowOcr if data else False)


@router.get("/versions/{version_id}/original")
def original(version_id: str, session: Current):
    with session.transaction() as (db, learner):
        row = retrieval.readable_source(db, learner, version_id, session.services.clock())
        body = versions.original_bytes(db, version_id)
        name = quote(row["name"], safe="")
        media_type = row["media_type"]
        if media_type.startswith("text/") and body.startswith((b"\xff\xfe", b"\xfe\xff")):
            media_type += "; charset=utf-16"
        return Response(
            body,
            media_type=media_type,
            headers={
                "Content-Disposition": f"inline; filename*=UTF-8''{name}",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
            },
        )


@router.get("/versions/{version_id}/chunks")
def chunks(version_id: str, session: Current):
    with session.transaction() as (db, learner):
        retrieval.readable_source(db, learner, version_id, session.services.clock())
        rows = db.execute(
            "SELECT id,text,page,paragraph,end_paragraph FROM chunks WHERE version_id=? ORDER BY ordinal",
            (version_id,),
        )
        return {"items": [retrieval.chunk_view(row) for row in rows]}


@router.get("/versions/{version_id}/chunks/{chunk_id}")
def chunk(version_id: str, chunk_id: str, session: Current):
    with session.transaction() as (db, learner):
        return retrieval.locate(db, learner, version_id, chunk_id, session.services.clock())


@router.post("/paths/{path}/search")
def search(path: str, session: Current, data: SearchInput):
    from .workspace import require_path

    with session.transaction() as (db, learner):
        require_path(db, learner, path)
    return retrieval.search(session, path, data.query)


@router.post("/courses/{course}/search")
def course_search(course: str, session: Current, data: SearchInput):
    from .courses import require_course

    with session.transaction() as (db, learner):
        require_course(db, learner, course)
    return retrieval.search(session, course, data.query, standalone=True)
