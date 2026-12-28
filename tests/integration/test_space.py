"""Exercise the public M1 contract across the real service, SQLite, parsers and index."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from server.main import create_app

from tools.make_handouts import make_pdf

PREFIX = "/api/v1"
ROOT = Path(__file__).resolve().parents[2]
LECTURE = "The scheduler selects a ready task."


@pytest.fixture
def database(tmp_path, monkeypatch):
    # Mandatory, deterministic, offline suite. No credentials are needed.
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.delenv("MP_EMBED_BASE_URL", raising=False)
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    return tmp_path / "space.sqlite3"


def api(client: TestClient, method, url, expected=200, **kwargs):
    r = client.request(method, PREFIX + url, **kwargs)
    assert r.status_code == expected, (method, url, r.status_code, r.text[:200])
    return r.json() if r.content else None


def start(client):
    return api(client, "GET", "/session")["learnerId"]


def workspace(c):
    lib = api(c, "POST", "/libraries", 201, json={"name": "课堂讲义"})
    path = api(
        c, "POST", "/paths", 201, json={"topic": "操作系统", "goal": "调度", "libraryIds": [lib["id"]]}
    )
    return lib["id"], path["id"]


def upload(c, lib, file, body, mime, doc=None):
    return api(
        c,
        "POST",
        f"/libraries/{lib}/documents",
        201,
        data={"documentId": doc} if doc else {},
        files={"file": (file, body, mime)},
    )


def search(c, path, query="scheduler"):
    return api(c, "POST", f"/paths/{path}/search", json={"query": query})


def test_path_lifecycle_restarts_and_rejects_foreign_ids(database):
    with TestClient(create_app(database)) as c, TestClient(create_app(database)) as other:
        learner = start(c)
        assert start(other) != learner
        assert api(c, "GET", "/paths")["items"] == []
        raw = {"topic": "  ", "goal": "", "libraryIds": []}
        assert api(c, "POST", "/paths", 422, json=raw)["code"] == "EMPTY_TOPIC"
        assert api(c, "GET", "/paths")["items"] == []
        raw["topic"] = "操作系统"
        draft = api(c, "POST", "/paths", 201, json=raw)
        assert draft["status"] == "DRAFT" and draft["revision"] == 1 and draft["createdAt"]
        url = f"/paths/{draft['id']}"
        assert api(other, "GET", url, 403)["code"] == "ACCESS_DENIED"
        point = {"name": "调度", "type": "概念", "active": True}
        modules = [{"title": "进程", "points": [point]}, {"title": "内存", "points": []}]
        raw.update(revision=1, modules=modules)
        first = api(c, "PUT", url, json=raw)
        assert first["status"] == "ACTIVE" and first["revision"] == 2
        first_id = first["modules"][0]["points"][0]["id"]
        assert api(c, "PUT", url, 409, json=raw)["code"] == "REVISION_CONFLICT"
        raw.update(revision=2, modules=list(reversed(first["modules"])))
        raw["modules"][1]["points"][0]["name"] = "进程调度"
        edited = api(c, "PUT", url, json=raw)
        assert edited["modules"][1]["points"][0]["id"] == first_id
        assert edited["createdAt"] == draft["createdAt"]
        foreign, _ = workspace(other)
        raw.update(revision=3, libraryIds=[foreign])
        api(c, "PUT", url, 403, json=raw)
        assert api(c, "GET", url) == edited
        raw.update(libraryIds=[])
        raw["modules"][1]["points"][0]["active"] = False
        final = api(c, "PUT", url, json=raw)
        assert final["status"] == "DRAFT"
        cookies = dict(c.cookies)
    with TestClient(create_app(database)) as fresh:
        fresh.cookies.update(cookies)
        assert start(fresh) == learner
        assert api(fresh, "GET", url) == final


def test_two_editors_same_revision_only_one_wins(database):
    with TestClient(create_app(database)) as c:
        start(c)
        lib, path = workspace(c)
        guard = Barrier(2)
        cookies = dict(c.cookies)

        def save(name):
            with TestClient(c.app) as tab:
                tab.cookies.update(cookies)
                guard.wait(timeout=8)
                return tab.put(
                    f"{PREFIX}/paths/{path}",
                    json={"revision": 1, "topic": name, "goal": "", "modules": [], "libraryIds": [lib]},
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ["并发修订甲", "并发修订乙"]))
        assert sorted(r.status_code for r in results) == [200, 409]
        winner = next(r.json() for r in results if r.status_code == 200)
        assert winner["revision"] == 2
        assert api(c, "GET", f"/paths/{path}") == winner


def test_replacement_archival_retrieval_scope_and_persistence(database):
    with TestClient(create_app(database)) as alice, TestClient(create_app(database)) as bob:
        start(alice)
        start(bob)
        lib, path = workspace(alice)
        other, other_path = workspace(bob)
        assert api(alice, "DELETE", f"/libraries/{lib}", 409)["code"] == "LIBRARY_IN_USE"
        api(bob, "GET", f"/libraries/{lib}/documents", 403)
        api(bob, "POST", f"/paths/{path}/search", 403, json={"query": "scheduler"})
        upload(bob, other, "lecture.pdf", make_pdf(8, "Another private scheduler."), "application/pdf")
        pdf = make_pdf(8, LECTURE)
        v1 = upload(alice, lib, "lecture.pdf", pdf, "application/pdf")
        assert v1["status"] == "READY"
        doc, old = v1["documentId"], v1["versionId"]
        original = f"/versions/{old}/original"
        assert alice.get(PREFIX + original).content == pdf
        before = search(alice, path)["hits"]
        assert before and {h["versionId"] for h in before} == {old}
        old_hit = next(h for h in before if h["page"] == 8)
        citation = f"/versions/{old}/chunks/{old_hit['chunkId']}"
        assert LECTURE in api(alice, "GET", citation)["text"]
        for url in (original, citation, f"/versions/{old}/chunks", f"/documents/{doc}/versions"):
            response = bob.get(PREFIX + url)
            assert response.status_code == 403 and "ready task" not in response.text
        assert not any(h["versionId"] == old for h in search(bob, other_path)["hits"])
        new = upload(alice, lib, "lecture.pdf", make_pdf(10, LECTURE), "application/pdf", doc)
        assert new["versionNumber"] > v1["versionNumber"]
        assert new["versionId"] != old and new["documentId"] == doc
        assert api(alice, "GET", f"/documents/{doc}/versions/{old}")["status"] == "ARCHIVED"
        current = search(alice, path)["hits"]
        assert current and all(h["versionId"] == new["versionId"] for h in current)
        assert any(h["page"] == 10 and LECTURE in h["text"] for h in current)
        assert api(alice, "GET", citation)["page"] == 8
        same_name = upload(alice, lib, "lecture.pdf", make_pdf(3, "Memory pages."), "application/pdf")
        assert same_name["documentId"] != doc
        for ext, mime in [("md", "text/markdown"), ("txt", "text/plain")]:
            example = ROOT / f"fixtures/example.{ext}"
            item = upload(alice, lib, example.name, example.read_bytes(), mime)
            chunks = api(alice, "GET", f"/versions/{item['versionId']}/chunks")["items"]
            assert chunks and all(h["paragraph"] > 0 for h in chunks)
            assert any("进程" in h["text"] for h in chunks)
        assert search(alice, path, "进程")["hits"]
        assert search(alice, path, "volcano")["hits"] == []
        cookies = dict(alice.cookies)
    with TestClient(create_app(database)) as fresh:
        fresh.cookies.update(cookies)
        assert fresh.get(PREFIX + original).content == pdf
        assert api(fresh, "GET", citation)["page"] == 8
        assert search(fresh, path)["hits"][0]["versionId"] == new["versionId"]
        api(fresh, "POST", f"/documents/{doc}/archive", 204)
        assert all(h["documentId"] != doc for h in search(fresh, path)["hits"])
        assert api(fresh, "GET", citation)["page"] == 8


def test_delayed_parse_cannot_reactivate_superseded_content(database):
    """Only the completion order is controlled. Both competing PDFs use the real parser."""
    from threading import Event

    from learning.library import create_engine

    engine = create_engine()
    started, finish = Event(), Event()

    class Delayed:
        store = engine.store
        search = engine.search

        def prepare(self, original):
            result = engine.prepare(original)
            if original.filename == "delay.pdf":
                started.set()
                assert finish.wait(20)
            return result

    with TestClient(create_app(database, engine=Delayed())) as c:
        start(c)
        lib, path = workspace(c)
        v1 = upload(c, lib, "lecture.pdf", make_pdf(8, LECTURE), "application/pdf")
        doc = v1["documentId"]

        def delay():
            with TestClient(c.app) as second:
                second.cookies.update(dict(c.cookies))
                return second.post(
                    f"{PREFIX}/libraries/{lib}/documents",
                    data={"documentId": doc},
                    files={"file": ("delay.pdf", make_pdf(9, LECTURE), "application/pdf")},
                )

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(delay)
            try:
                assert started.wait(10)
                assert search(c, path)["hits"][0]["versionId"] == v1["versionId"]
                v3 = upload(c, lib, "current.pdf", make_pdf(10, LECTURE), "application/pdf", doc)
            finally:
                finish.set()
            delayed = future.result(timeout=10)
            assert delayed.status_code in (201, 409)
        rows = api(c, "GET", f"/documents/{doc}/versions")["items"]
        assert [v["status"] for v in rows] == ["READY", "SUPERSEDED", "ARCHIVED"]
        assert rows[0]["versionId"] == v3["versionId"]
        assert {h["versionId"] for h in search(c, path)["hits"]} == {v3["versionId"]}
        assert c.get(f"{PREFIX}/versions/{rows[1]['versionId']}/chunks").status_code in {
            403,
            404,
            409,
            410,
        }
        api(c, "POST", f"/versions/{rows[1]['versionId']}/retry", 409, json={})


def test_index_outage_then_retry_and_unavailable_original(database):
    """Inject a failed embedding service, then switch back to the production implementation."""
    import sqlite3
    from dataclasses import replace

    from learning.library import create_engine

    engine = create_engine()

    class Outage:
        store = engine.store
        search = engine.search
        unavailable = True

        def prepare(self, original):
            result = engine.prepare(original)
            if original.filename == "next.txt" and self.unavailable:
                return replace(
                    result,
                    status="PENDING_INDEX",
                    code="INDEX_UNAVAILABLE",
                    chunks=[replace(chunk, vector=None, encoder=None) for chunk in result.chunks],
                )
            return result

    adapter = Outage()
    with TestClient(create_app(database, engine=adapter)) as c:
        start(c)
        lib, path = workspace(c)
        v1 = upload(c, lib, "first.txt", b"The scheduler selects a task.", "text/plain")
        hit = search(c, path)["hits"][0]
        v2 = api(
            c,
            "POST",
            f"/libraries/{lib}/documents",
            202,
            files={"file": ("next.txt", b"New scheduler note.", "text/plain")},
            data={"documentId": v1["documentId"]},
        )
        assert v2["status"] == "PENDING_INDEX"
        assert search(c, path)["hits"][0]["versionId"] == v1["versionId"]
        with sqlite3.connect(database) as db:
            rows = db.execute(
                "SELECT text FROM chunks WHERE version_id=?", (v2["versionId"],)
            ).fetchall()
            assert rows == [("New scheduler note.",)]
        adapter.unavailable = False
        complete = api(c, "POST", f"/versions/{v2['versionId']}/retry", json={})
        assert complete["status"] == "READY" and complete["versionId"] == v2["versionId"]
        assert search(c, path)["hits"][0]["versionId"] == v2["versionId"]
        with sqlite3.connect(database) as db:
            db.execute("DELETE FROM version_originals WHERE version_id=?", (v1["versionId"],))
        for endpoint in ("original", "chunks", f"chunks/{hit['chunkId']}"):
            response = c.get(f"{PREFIX}/versions/{v1['versionId']}/{endpoint}")
            assert response.status_code in (404, 410)
            assert "selects a task" not in response.text


def test_same_origin_static_entry_and_pdf_icon(database, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<title>MasteryPath</title>")
    (dist / "mark.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    with TestClient(create_app(database, web_dist=dist)) as c:
        assert "MasteryPath" in c.get("/").text
        icon = c.get("/favicon.ico", follow_redirects=True)
        assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
        assert not c.cookies
        assert c.get("/api/v1/health").json()["status"] == "ok"
        assert c.get("/api/v1/paths").status_code == 401
        assert c.get("/api/v1/does-not-exist").status_code == 404


@pytest.mark.parametrize(
    "encoding,marker,charset",
    [
        ("utf-16-le", b"\xff\xfe", "utf-16"),
        ("utf-16-be", b"\xfe\xff", "utf-16"),
        ("utf-8", b"", "utf-8"),
    ],
)
def test_source_encoding_and_bytes_match(database, encoding, marker, charset):
    with TestClient(create_app(database)) as c:
        start(c)
        library, _ = workspace(c)
        message = "调度器选择就绪任务。"
        source = marker + message.encode(encoding)
        value = upload(c, library, "讲义.txt", source, "text/plain")
        assert value["status"] == "READY"
        r = c.get(PREFIX + f"/versions/{value['versionId']}/original")
        assert r.status_code == 200 and r.content == source
        assert r.headers["content-type"].lower() == f"text/plain; charset={charset}"
        assert r.text == message
