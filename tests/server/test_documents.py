"""独立验证服务端的权限、版本切换、原件和事务，不代替真实解析与检索验收。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from contracts.materials import Chunk, Original, Parsed
from server.http import FILE_LIMIT

API = "/api/v1"


class ControlledEngine:
    def __init__(self):
        self.pending = False
        self.fail_write = False
        self.delay = False
        self.received = Event()
        self.proceed = Event()
        self.lookup = None
        self.search_failure = False

    def prepare(self, original: Original):
        if self.delay:
            self.delay = False
            self.received.set()
            assert self.proceed.wait(8)
        if original.content == b"parse failure":
            raise ValueError("SYNTHETIC_INTERNAL_MESSAGE")
        if original.content.startswith(b"%PDF-") and not original.allow_ocr:
            return Parsed("NEEDS_OCR", code="OCR_REQUIRED", message="请确认")
        return Parsed(
            "PENDING_INDEX" if self.pending else "READY",
            [
                Chunk(f"c{original.version_id}-{i}", text, paragraph=i, end_paragraph=i)
                for i, text in enumerate(original.content.decode().splitlines(), 1)
            ],
        )

    def store(self, db, original, parsed):
        assert db.in_transaction
        db.execute("DELETE FROM chunks WHERE version_id=?", (original.version_id,))
        db.executemany(
            "INSERT INTO chunks VALUES (?,?,?,?,?,?,?)",
            [
                (c.chunk_id, original.version_id, i, c.text, c.page, c.paragraph, c.end_paragraph)
                for i, c in enumerate(parsed.chunks, 1)
            ],
        )
        if self.fail_write:
            raise sqlite3.OperationalError("SYNTHETIC_INTERNAL_MESSAGE")

    def search(self, db, query, allowed_version_ids, limit=4):
        assert db.execute("PRAGMA query_only").fetchone()[0] == 1
        if self.search_failure:
            return {"code": "RETRIEVAL_UNAVAILABLE"}
        hits = []
        for uid in allowed_version_ids:
            for row in db.execute(
                """SELECT c.id AS chunkId,c.version_id AS versionId,v.document_id AS documentId,
                          d.library_id AS libraryId
                   FROM chunks c JOIN document_versions v ON c.version_id=v.id
                   JOIN documents d ON v.document_id=d.id
                   WHERE c.version_id=? AND instr(c.text,?)>0 ORDER BY c.ordinal""",
                (uid, query),
            ):
                hits.append(dict(row) | {"text": "DO_NOT_TRUST_RESULTS"})
        if self.lookup:
            self.lookup(hits)
        return {"method": "KEYWORD", "hits": hits}


@pytest.fixture
def adapter():
    return ControlledEngine()


@pytest.fixture
def browser(adapter, factory):
    with TestClient(factory(engine=adapter)) as c:
        c.get(API + "/session")
        yield c


def setup(c):
    lib = c.post(API + "/libraries", json={"name": "讲义"}).json()["id"]
    path = c.post(API + "/paths", json={"topic": "调度", "libraryIds": [lib]}).json()["id"]
    return lib, path


def upload(c, lib, content=b"scheduler v1", doc=None, filename="lecture.txt", **data):
    if doc is not None:
        data["documentId"] = doc
    return c.post(f"{API}/libraries/{lib}/documents", data=data, files={"file": (filename, content)})


def docs(c, lib):
    return c.get(f"{API}/libraries/{lib}/documents").json()["items"]


def search(c, path, query="scheduler"):
    return c.post(f"{API}/paths/{path}/search", json={"query": query})


def test_search_replace_preserve_historical_citations_and_guard_delete(browser, adapter):
    c = browser
    lib, path = setup(c)
    one = upload(c, lib).json()
    assert one["status"] == "READY" and one["versionNumber"] == 1
    doc, old = one["documentId"], one["versionId"]
    assert docs(c, lib) == [
        {
            "documentId": doc,
            "name": "lecture.txt",
            "activeVersionId": old,
            "activeVersionNumber": 1,
            "candidate": None,
        }
    ]
    hit = search(c, path).json()["hits"][0]
    assert hit["versionId"] == old and hit["text"] == "scheduler v1" and not hit["historical"]
    assert hit["paragraph"] == 1 and hit["libraryName"] == "讲义"
    assert search(c, path, "volcano").json() == {"method": "KEYWORD", "hits": []}
    adapter.pending = True
    pending = upload(c, lib, b"scheduler v2", doc, "another.md")
    assert pending.status_code == 202 and pending.json()["status"] == "PENDING_INDEX"
    vid = pending.json()["versionId"]
    assert c.get(f"{API}/versions/{vid}/chunks").status_code == 410
    assert docs(c, lib)[0]["candidate"] == pending.json()
    assert docs(c, lib)[0]["activeVersionId"] == old
    assert search(c, path).json()["hits"] == [hit]
    adapter.pending = False
    current = c.post(f"{API}/versions/{vid}/retry", json={})
    assert current.status_code == 200 and current.json()["status"] == "READY"
    assert current.json()["versionNumber"] == 2
    assert c.post(f"{API}/versions/{vid}/retry").status_code == 409
    assert search(c, path).json()["hits"][0]["versionId"] == vid
    assert c.get(f"{API}/documents/{doc}/versions/{old}").json()["status"] == "ARCHIVED"
    assert c.get(f"{API}/documents/{doc}/versions/{old}").json()["name"] == "lecture.txt"
    url = f"{API}/versions/{old}/chunks/{hit['chunkId']}"
    assert c.get(url).json() == hit | {"historical": True}
    original = c.get(f"{API}/versions/{old}/original")
    assert original.content == b"scheduler v1" and "no-store" in original.headers["Cache-Control"]
    with c.app.state.services.database.transaction(write=True) as db:
        db.execute("INSERT INTO fixture_citations VALUES (?)", (hit["chunkId"],))
    request = {"topic": "调度", "revision": 1, "goal": "", "libraryIds": [], "modules": []}
    assert c.put(f"{API}/paths/{path}", json=request).status_code == 200
    assert not search(c, path).json()["hits"]
    assert c.delete(f"{API}/libraries/{lib}").status_code == 409
    assert c.get(url).json()["text"] == "scheduler v1"
    with c.app.state.services.database.transaction(write=True) as db:
        db.execute("DELETE FROM fixture_citations")
    assert c.delete(f"{API}/libraries/{lib}").status_code == 204
    with c.app.state.services.database.transaction() as db:
        for table in ["version_originals", "document_versions", "documents", "chunks"]:
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_same_name_different_document_and_no_cross_library_replacement(browser):
    lib, _ = setup(browser)
    extra, _ = setup(browser)
    a, b = upload(browser, lib).json(), upload(browser, lib).json()
    assert a["documentId"] != b["documentId"] and len(docs(browser, lib)) == 2
    assert upload(browser, extra, doc=a["documentId"]).status_code == 403
    assert docs(browser, extra) == []
    assert browser.get(f"{API}/documents/{a['documentId']}/versions/{b['versionId']}").status_code == 403


@pytest.mark.parametrize("action", ["replace", "archive", "retry"])
def test_only_latest_candidate_completion_can_change_active_version(browser, adapter, action):
    c = browser
    lib, path = setup(c)
    first = upload(c, lib).json()
    doc = first["documentId"]
    adapter.delay = True
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(upload, c, lib, b"scheduler v2", doc)
        try:
            assert adapter.received.wait(5)
            second = docs(c, lib)[0]["candidate"]
            assert second["status"] == "PROCESSING"
            assert search(c, path).json()["hits"][0]["versionId"] == first["versionId"]
            if action == "replace":
                fresh = upload(c, lib, b"scheduler v3", doc).json()
                expected = fresh["versionId"]
            elif action == "archive":
                assert c.post(f"{API}/documents/{doc}/archive").status_code == 204
                expected = None
            else:
                repeated = c.post(f"{API}/versions/{second['versionId']}/retry")
                assert repeated.status_code == 200
                expected = second["versionId"]
        finally:
            adapter.proceed.set()
        result = future.result(timeout=5)
        assert result.status_code == 409 and result.json()["code"] == "STALE_CANDIDATE"
    current = docs(c, lib)[0]
    assert current["activeVersionId"] == expected and current["candidate"] is None
    if action != "retry":
        old = c.get(f"{API}/documents/{doc}/versions/{second['versionId']}").json()
        assert old["status"] == "SUPERSEDED"
        assert c.post(f"{API}/versions/{old['versionId']}/retry").status_code == 409
    if action == "archive":
        assert not search(c, path).json()["hits"]
        assert upload(c, lib, b"scheduler restored", doc).json()["status"] == "READY"


def test_prepare_error_failed_store_and_retry(browser, adapter):
    c = browser
    lib, path = setup(c)
    first = upload(c, lib).json()
    doc = first["documentId"]
    failed = upload(c, lib, b"parse failure", doc)
    assert failed.json()["status"] == "FAILED" and failed.json()["code"] == "PARSE_FAILED"
    assert "SYNTHETIC_INTERNAL_MESSAGE" not in failed.text
    adapter.fail_write = True
    bad_save = upload(c, lib, b"scheduler after recovery", doc)
    assert bad_save.status_code == 503 and bad_save.json()["code"] == "STORE_FAILED"
    assert "SYNTHETIC_INTERNAL_MESSAGE" not in bad_save.text
    current = docs(c, lib)[0]
    assert current["candidate"]["status"] == "FAILED"
    assert current["activeVersionId"] == first["versionId"]
    assert search(c, path).json()["hits"][0]["text"] == "scheduler v1"
    vid = current["candidate"]["versionId"]
    with c.app.state.services.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM chunks WHERE version_id=?", (vid,)).fetchone()[0] == 0
    adapter.fail_write = False
    assert c.post(f"{API}/versions/{vid}/retry").json()["status"] == "READY"
    assert search(c, path).json()["hits"][0]["text"] == "scheduler after recovery"


def test_ocr_requires_explicit_confirmation(browser):
    lib, _ = setup(browser)
    result = upload(browser, lib, b"%PDF-scan", filename="扫描件.pdf")
    assert result.status_code == 202 and result.json()["status"] == "NEEDS_OCR"
    endpoint = f"{API}/versions/{result.json()['versionId']}/retry"
    for request in ({}, {"allowOcr": False}, {"allowOcr": "yes"}):
        assert browser.post(endpoint, json=request).status_code == 422
    assert browser.post(endpoint, json={"allowOcr": True}).json()["status"] == "READY"


def test_foreign_identity_has_no_access_to_metadata_original_chunks_or_search(browser, factory, adapter):
    c = browser
    lib, path = setup(c)
    saved = upload(c, lib).json()
    doc, vid = saved["documentId"], saved["versionId"]
    chunk_id = search(c, path).json()["hits"][0]["chunkId"]
    assert upload(c, lib, learnerId="alice").status_code == 422
    assert upload(c, lib, allowOcr="yes").status_code == 422
    assert (
        c.post(f"{API}/paths/{path}/search", json={"query": "q", "allowedVersionIds": [vid]}).status_code
        == 422
    )
    with TestClient(factory(engine=adapter)) as other:
        other.get(API + "/session")
        for url in (
            f"/libraries/{lib}/documents",
            f"/documents/{doc}/versions",
            f"/documents/{doc}/versions/{vid}",
            f"/versions/{vid}/original",
            f"/versions/{vid}/chunks",
            f"/versions/{vid}/chunks/{chunk_id}",
        ):
            denied = other.get(API + url)
            assert denied.status_code == 403 and "scheduler" not in denied.text
        assert upload(other, lib).status_code == 403
        assert other.post(f"{API}/documents/{doc}/archive").status_code == 403
        assert other.post(f"{API}/versions/{vid}/retry").status_code == 403
        assert search(other, path).status_code == 403
    assert docs(c, lib)[0]["activeVersionId"] == vid


def test_revalidate_raw_hits_and_scope_after_selection(browser, adapter):
    c = browser
    lib, path = setup(c)
    saved = upload(c, lib).json()
    other, unrelated = setup(c)
    upload(c, other, b"scheduler other")
    external = search(c, unrelated).json()["hits"][0]
    adapter.lookup = lambda hits: hits.extend([external, hits[0], hits[0] | {"chunkId": "unknown"}])
    answer = search(c, path).json()["hits"]
    assert len(answer) == 1 and answer[0]["text"] == "scheduler v1"

    def remove_access(hits):
        assert len(hits) == 1
        assert c.post(f"{API}/documents/{saved['documentId']}/archive").status_code == 204

    adapter.lookup = remove_access
    assert search(c, path).json()["hits"] == []
    adapter.search_failure = True
    assert search(c, path).status_code == 503


def test_bounds_and_missing_original_and_missing_position(browser):
    c = browser
    lib, path = setup(c)
    for filename, content in [
        ("test.exe", b"abc"),
        ("bad.pdf", b"abc"),
        ("a.txt", b"a\x00b"),
        ("../bad.md", b"x"),
        ("a.md", b""),
        ("a.txt", b"%PDF-a"),
    ]:
        assert upload(c, lib, content, filename=filename).status_code == 422
    assert upload(c, lib, b"x" * (FILE_LIMIT + 1)).status_code == 413
    assert docs(c, lib) == []
    saved = upload(c, lib, b"\n".join([b"x" * 1200] * 8)).json()
    vid = saved["versionId"]
    hits = search(c, path, "x").json()["hits"]
    assert len(hits) == 4 and sum(len(hit["text"]) for hit in hits) == 4000
    assert c.get(f"{API}/versions/{vid}/chunks/not_real").status_code == 410
    with c.app.state.services.database.transaction(write=True) as db:
        db.execute("DELETE FROM version_originals WHERE version_id=?", (vid,))
    for suffix in ["original", "chunks", "chunks/" + hits[0]["chunkId"]]:
        unavailable = c.get(f"{API}/versions/{vid}/{suffix}")
        assert unavailable.status_code == 410 and unavailable.json()["code"] == "SOURCE_UNAVAILABLE"
    assert not search(c, path, "x").json()["hits"]


def test_bom_text_reaches_the_decoder():
    from server.versions import validate_file

    for bom, encoding in [(b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")]:
        assert validate_file("资料.txt", bom + "第 1 章".encode(encoding)) == "text/plain"


def test_rebuild_uses_saved_chunks_without_resending_scan(factory):
    class Rebuilder(ControlledEngine):
        prepared = 0
        rebuilt = 0

        def prepare(self, original):
            self.prepared += 1
            assert original.allow_ocr
            return Parsed("PENDING_INDEX", [Chunk("scan1", "已校对正文", page=1)])

        def pending_chunks(self, db, version_id):
            state = db.execute(
                "SELECT status FROM document_versions WHERE id=?", (version_id,)
            ).fetchone()
            assert state["status"] == "PENDING_INDEX"
            row = db.execute(
                "SELECT id,text,page FROM chunks WHERE version_id=?", (version_id,)
            ).fetchone()
            return [Chunk(row["id"], row["text"], page=row["page"])]

        def rebuild(self, chunks):
            self.rebuilt += 1
            assert chunks == [Chunk("scan1", "已校对正文", page=1)]
            if self.rebuilt == 1:
                raise RuntimeError("SYNTHETIC_UPSTREAM_ERROR")
            return Parsed("READY", chunks)

    engine = Rebuilder()
    with TestClient(factory(engine=engine)) as c:
        c.get(API + "/session")
        lib, _ = setup(c)
        scan = upload(c, lib, b"%PDF-scanned", filename="scan.pdf", allowOcr="true").json()
        endpoint = f"{API}/versions/{scan['versionId']}/retry"
        assert c.post(endpoint, json={}).json()["status"] == "PENDING_INDEX"
        engine.fail_write = True
        assert c.post(endpoint, json={}).status_code == 503
        assert docs(c, lib)[0]["candidate"]["status"] == "PENDING_INDEX"
        engine.fail_write = False
        assert c.post(endpoint, json={}).json()["status"] == "READY"
        assert (engine.prepared, engine.rebuilt) == (1, 3)
        assert c.get(f"{API}/versions/{scan['versionId']}/chunks/scan1").json()["text"] == "已校对正文"
