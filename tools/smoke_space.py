"""Cold-start M1 with isolated storage. Exercise real TCP, cookies, BLOBs, search and restart."""

from __future__ import annotations

import argparse
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from make_handouts import ROOT, make_pdf


@contextmanager
def free_address():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"


@contextmanager
def service(
    client,
    db: Path,
    embedding: str | None,
    *,
    deepseek: bool = False,
    clock: Path | None = None,
    root: Path = ROOT,
):
    # Never inherit an external credential, custom data directory or model from a developer's shell.
    env = {
        k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT") if k in os.environ
    }
    env.update(MP_DB=str(db), MP_REMOTE_ENABLED="0")
    if embedding:
        env.update(MP_EMBED_BASE_URL=embedding, MP_EMBED_MODEL="unreachable-probe")
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "server.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(client.base_url.port),
        "--no-access-log",
        "--log-level",
        "warning",
    ]
    if deepseek:
        if root != ROOT or clock or embedding:
            raise ValueError("外部探针仅适用于当前版本、独立时钟和内置索引。")
        for name in ("MP_EVAL_LEDGER", "MP_DEEPSEEK_KEY_FILE"):
            if name in os.environ:
                env[name] = os.environ[name]
        cmd = [sys.executable, "-m", "tools.verification_api", "--port", str(client.base_url.port)]
    if clock:
        # The test-only server checks that MP_DB is separate. The application has no clock route.
        env.pop("MP_DB")
        cmd = [
            sys.executable,
            "-m",
            "tests.server.clocked_app",
            "--database",
            str(db),
            "--clock-file",
            str(clock),
            "--port",
            str(client.base_url.port),
        ]
    process = subprocess.Popen(cmd, cwd=root, env=env)
    try:
        deadline = time.monotonic() + 20
        while process.poll() is None and time.monotonic() < deadline:
            try:
                ready = client.get("health", timeout=1).status_code == 200
            except httpx.TransportError:
                ready = False
            if ready:
                yield process.pid
                return
            time.sleep(0.1)
        raise RuntimeError("服务未能在 20 秒内就绪。")
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise RuntimeError("服务器未正常结束。") from None


def checked(response, status=200):
    if response.status_code != status:
        raise AssertionError(f"{response.request.url.path} 返回 {response.status_code}，期望 {status}")
    return response.json()


def exercise(db, c):
    target = "The scheduler selects a ready task."

    def post(uri, **body):
        return checked(c.post(uri, json=body), 201)

    def search():
        return checked(c.post(f"paths/{pid}/search", json={"query": "scheduler"}))

    with service(c, db, None) as proc1:
        me = checked(c.get("session"))["learnerId"]
        assert not checked(c.get("paths"))["items"]
        path = post("paths", topic="操作系统", goal="复盘调度算法", libraryIds=[])
        pid = path["id"]
        lib = post("libraries", name="自学资料")["id"]
        metadata = {"topic": path["topic"], "goal": path["goal"], "libraryIds": [lib], "revision": 1}
        point = {"name": "进程调度", "active": True, "type": "概念"}
        metadata["modules"] = [{"title": "进程", "points": [point]}]
        saved = checked(c.put("paths/" + pid, json=metadata))
        assert saved["status"] == "ACTIVE"
        upload = f"libraries/{lib}/documents"
        for ext, mime in [("txt", "text/plain"), ("md", "text/markdown")]:
            file = ROOT / f"fixtures/example.{ext}"
            sample = checked(c.post(upload, files={"file": (file.name, file.read_bytes(), mime)}), 201)
            assert sample["status"] == "READY"
        data = make_pdf(8, target)
        first = checked(c.post(upload, files={"file": ("lecture.pdf", data, "application/pdf")}), 201)
        assert first["status"] == "READY"
        match = search()
        assert match["method"] == "VECTOR"
        old = next(h for h in match["hits"] if target in h["text"])
        assert old["page"] == 8
        old_uri = f"versions/{old['versionId']}"
        source = f"{old_uri}/chunks/{old['chunkId']}"
        with httpx.Client(base_url=c.base_url, trust_env=False) as other:
            assert checked(other.get("session"))["learnerId"] != me
            assert other.get(source).status_code == other.get(f"{old_uri}/original").status_code == 403
    with free_address() as offline, service(c, db, offline + "/v1") as proc2:
        assert proc1 != proc2 and checked(c.get("session"))["learnerId"] == me
        assert checked(c.get(f"paths/{pid}")) == saved
        assert c.get(f"{old_uri}/original").content == data
        outage = search()
        assert outage["method"] == "KEYWORD" and outage["hits"][0]["page"] == 8
        pending = checked(
            c.post(
                upload,
                files={"file": ("lecture.pdf", make_pdf(10, target), "application/pdf")},
                data={"documentId": first["documentId"]},
            ),
            202,
        )
        assert pending["status"] == "PENDING_INDEX"
        assert search()["hits"][0]["versionId"] == first["versionId"]
    with service(c, db, None) as proc3:
        assert proc2 != proc3
        ready = checked(c.post(f"versions/{pending['versionId']}/retry", json={}))
        assert ready["status"] == "READY"
        match = search()
        assert match["method"] == "VECTOR"
        assert all(h["versionId"] != first["versionId"] for h in match["hits"])
        assert any(h["page"] == 10 and target in h["text"] for h in match["hits"] if "page" in h)
        previous = checked(c.get(source))
        assert previous["historical"] and previous["page"] == 8 and target in previous["text"]
        assert c.get(f"{old_uri}/original").content == data
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT count(*) FROM version_originals").fetchone() == (4,)
        assert conn.execute(
            "SELECT count(*) FROM chunks WHERE live=1 AND version_id=?", (first["versionId"],)
        ).fetchone() == (0,)
    print(
        "通过 · 三次进程启动、会话/地图/原件持久化、双用户隔离、TXT/MD/PDF、向量故障、补建、历史页和外键"
    )
    print("索引", "词元向量（无需模型权重）", "· 旧版 8 页 → 同范围关键词 → 新版 10 页")


def main():
    parser = argparse.ArgumentParser()
    parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        with free_address() as addr:
            url = addr + "/api/v1/"
        with httpx.Client(base_url=url, trust_env=False, timeout=45) as client:
            exercise(Path(tmp) / "isolated.sqlite3", client)


if __name__ == "__main__":
    main()
