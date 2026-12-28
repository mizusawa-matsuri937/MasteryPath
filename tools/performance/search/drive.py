"""一次性课程、会话及原件均在独立的回环应用中产生。"""

import secrets
import shutil
import socket
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Thread
from time import monotonic, perf_counter, sleep
from unittest.mock import patch

import httpx
import uvicorn

from learning.library import create_engine
from learning.providers.embedding import LocalEncoder
from learning.providers.remote import ProviderError
from server.db import Database
from server.main import create_app

from .corpus import PARAGRAPHS, source
from .measure import Document, measure


class CheckFailed(Exception):
    """只报告检查名和状态码，隐藏认证信息、响应正文及文件位置。"""


def require(value: bool, label: str) -> None:
    if not value:
        raise CheckFailed(label)


@contextmanager
def service(db: Database, engine):
    app = create_app(db.path, engine=engine)
    server = uvicorn.Server(
        uvicorn.Config(app, access_log=False, log_level="error", timeout_graceful_shutdown=5)
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1/"
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 20
            while not server.started:
                require(thread.is_alive() and monotonic() < deadline, "SERVICE_START")
                sleep(0.02)
            with (
                httpx.Client(base_url=base, trust_env=False, timeout=30) as teacher,
                httpx.Client(base_url=base, trust_env=False, timeout=15) as student,
            ):
                yield teacher, student
        finally:
            server.should_exit = True
            thread.join(10)
            require(not thread.is_alive(), "SERVICE_STOP")


def post(client: httpx.Client, url: str, status=201, **kwargs) -> dict:
    response = client.post(url, **kwargs)
    require(response.status_code == status, f"{url.split('/')[-1]} HTTP {response.status_code}")
    return response.json() if response.content else {}


def classroom(teacher: httpx.Client, name: str) -> tuple[dict, str]:
    course = post(teacher, "courses", json={"name": name, "term": "合成演练"})
    library = post(teacher, f"courses/{course['id']}/libraries", json={"name": "操作系统"})["id"]
    return course, library


def setup(db: Database, teacher: httpx.Client, student: httpx.Client) -> tuple[str, str]:
    for client, name in ((teacher, "p3-teacher"), (student, "p3-student")):
        post(
            client,
            "auth/register",
            json={"username": name, "displayName": name, "password": secrets.token_hex(16)},
        )
    # 唯一预置的业务状态是合成教师的资格。其余都经过当前应用接口。
    with db.transaction(write=True) as conn:
        conn.execute("UPDATE accounts SET qualification='APPROVED' WHERE username='p3-teacher'")
    course, library = classroom(teacher, "模拟甲班")
    post(student, "courses/join", 200, json={"courseId": course["id"], "code": course["inviteCode"]})
    return course["id"], library


def upload(teacher: httpx.Client, library: str, content: bytes, document: str | None = None) -> dict:
    result = post(
        teacher,
        f"libraries/{library}/documents",
        files={"file": ("lecture.txt", content, "text/plain")},
        data={"documentId": document} if document else {},
    )
    require(result["status"] == "READY", "INDEX_NOT_READY")
    return result


def check_space(path: Path, remaining: int):
    # 预估每卷 512 KiB，另留 2 GiB；运行中按剩余工作量复查。
    required = 2 * 1024**3 + remaining * 512 * 1024
    require(shutil.disk_usage(path).free >= required, "LOW_DISK_SPACE")


def generate(
    db: Database, teacher: httpx.Client, library: str, count: int
) -> tuple[list[Document], str]:
    documents = []
    digest = sha256()
    for n in range(1, count + 1):
        if (n - 1) % 100 == 0:
            check_space(db.path.parent, count - n + 1)
            if n > 1:
                print(f"入库 {n - 1}/{count}", file=sys.stderr, flush=True)
        content = source(n)
        digest.update(len(content).to_bytes(4, "big"))
        digest.update(content)
        row = upload(teacher, library, content)
        documents.append(Document(n, row["documentId"], row["versionId"]))
    return documents, digest.hexdigest()


def audit(db: Database, count: int) -> dict:
    with db.transaction() as conn:
        docs, total_bytes = conn.execute(
            """SELECT count(*),sum(length(o.content)) FROM documents d
               JOIN document_versions v ON v.id=d.active_version_id AND v.document_id=d.id
               JOIN version_originals o ON o.version_id=v.id
               WHERE v.status='READY' AND v.version_number=1"""
        ).fetchone()
        versions, smallest, largest = conn.execute(
            """SELECT count(*),min(n),max(n) FROM
               (SELECT count(*) AS n FROM chunks GROUP BY version_id)"""
        ).fetchone()
        live = conn.execute(
            "SELECT count(*) FROM chunks WHERE live=1 AND encoder=? AND length(vector)=2048",
            (LocalEncoder.name,),
        ).fetchone()[0]
        require(docs == versions == count, "DOCUMENT_COUNT")
        require(smallest == largest == PARAGRAPHS and live == count * PARAGRAPHS, "CHUNK_COUNT")
    return {
        "documents": docs,
        "chunksPerDocument": smallest,
        "liveVectors": live,
        "originalBytes": total_bytes,
        "databaseBytes": db.path.stat().st_size,
    }


class Unavailable(LocalEncoder):
    def encode(self, texts, timeout):
        raise ProviderError("PROBE_UNAVAILABLE")


class Delayed(LocalEncoder):
    def encode(self, texts, timeout):
        sleep(timeout + 0.15)
        return super().encode(texts, timeout)


def controls(teacher, student, course, library, engine, observations):
    """在计时完成后单独加控制样本，避免改变 1 万份计时范围。"""
    url = f"courses/{course}/search"

    def query(text):
        return post(student, url, 200, json={"query": text})

    other, other_library = classroom(teacher, "模拟乙班")
    shadow = upload(teacher, other_library, b"othercourse currentedition")
    outside = f"versions/{shadow['versionId']}/original"
    require(student.get(outside).status_code == 403, "CROSS_CLASS_ORIGINAL")
    post(student, f"courses/{other['id']}/search", 403, json={"query": "othercourse"})
    require(query("othercourse") == {"method": "VECTOR", "hits": []}, "CROSS_CLASS_HIT")
    observations["crossClass"] = True

    old = upload(teacher, library, b"firstedition")
    previous = query("firstedition")["hits"]
    require(len(previous) == 1 and previous[0]["versionId"] == old["versionId"], "INITIAL_VERSION")
    current = upload(teacher, library, b"currentedition", old["documentId"])
    require(current["versionNumber"] == 2, "VERSION_ADVANCE")
    archived = f"versions/{old['versionId']}"
    citation = f"{archived}/chunks/{previous[0]['chunkId']}"
    history = student.get(citation).json()
    require(history["historical"] and history["text"] == "firstedition", "HISTORY")
    require(student.get(f"{archived}/original").content == b"firstedition", "HISTORY_ORIGINAL")
    require(query("firstedition") == {"method": "VECTOR", "hits": []}, "ARCHIVED_VISIBLE")
    require(query("nomatchingdocument") == {"method": "VECTOR", "hits": []}, "NO_HIT")
    observations.update(history=True, noMatch=True)

    with patch.object(engine, "search", side_effect=OSError("injected retrieval outage")):
        error = post(student, url, 503, json={"query": "currentedition"})
        require(error["code"] == "RETRIEVAL_UNAVAILABLE", "RETRIEVAL_FAILURE")
        observations["injectedOutage"] = error["code"]

    class LeaveDuringQuery(LocalEncoder):
        def encode(self, texts, timeout):
            # 检索器已拿到初始授权列表，返回候选前从同一账号的第二个请求退班。
            post(student, f"courses/{course}/leave", 204, json={"confirm": True})
            return super().encode(texts, timeout)

    original_encoder = engine.encoder
    try:
        for label, encoder, method in (
            ("current", original_encoder, "VECTOR"),
            ("unavailable", Unavailable(), "KEYWORD"),
            ("deadline", Delayed(), "KEYWORD"),
        ):
            engine.encoder = encoder
            start = perf_counter()
            result = query("currentedition")
            elapsed = (perf_counter() - start) * 1000
            hits = result["hits"]
            observations[label] = {"ms": elapsed, "method": result["method"], "hits": len(hits)}
            require(result["method"] == method, f"{label}_METHOD")
            require(len(hits) == 1 and hits[0]["versionId"] == current["versionId"], f"{label}_SCOPE")
            if label == "deadline":
                require(elapsed >= 1950, "TIMEOUT_NOT_EXERCISED")
            if label == "unavailable":
                require(query("firstedition") == {"method": "KEYWORD", "hits": []}, "FALLBACK_ARCHIVED")
        engine.encoder = LeaveDuringQuery()
        denied = post(student, url, 403, json={"query": "currentedition"})
        require(denied["code"] == "ACCESS_DENIED", "IN_FLIGHT_AUTHORIZATION")
        observations["revokedDuringQuery"] = True
        engine.encoder = original_encoder
        for path in (citation, f"{archived}/original", f"versions/{current['versionId']}/original"):
            require(student.get(path).status_code == 403, "REVOKED_SOURCE")
        post(student, url, 403, json={"query": "currentedition"})
        observations["revoked"] = True
    finally:
        engine.encoder = original_encoder


def execute(directory: Path, count: int, report: dict):
    db = Database(directory / "p3.sqlite3")
    engine = create_engine(encoder=LocalEncoder())
    check_space(directory, count)
    with service(db, engine) as (teacher, student):
        course, library = setup(db, teacher, student)
        start = perf_counter()
        documents, digest = generate(db, teacher, library, count)
        report["generationSeconds"] = perf_counter() - start
        report["corpus"] = audit(db, count) | {"sourceSha256": digest}
        report.update(measure(student, f"courses/{course}/search", library, documents))
        report["controls"] = {}
        controls(teacher, student, course, library, engine, report["controls"])
