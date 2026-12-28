"""Exercise the previous release over TCP, then upgrade the same storage and browser.

Run from a full Git checkout. No identity data from the operator's computer is used.
"""

from __future__ import annotations

import argparse
import secrets
import sqlite3
import subprocess
import tarfile
import tempfile
from pathlib import Path

import httpx
from make_handouts import ROOT, make_pdf
from smoke_learning import events
from smoke_space import checked, free_address, service

M2 = "b55a71772defbf873adc2d84c0f54a989e6dfd68"
STATEMENT = "The scheduler selects a ready task."


def previous_release(dest, repository):
    dest.mkdir()
    # This exact tree has passed the same isolation checks as the release candidate.
    with subprocess.Popen(
        ["git", "archive", M2, "server", "learning", "contracts"], cwd=repository, stdout=subprocess.PIPE
    ) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as files:
            for entry in files:
                path = (dest / entry.name).resolve()
                if dest.resolve() not in path.parents or not (entry.isdir() or entry.isfile()):
                    raise ValueError("归档包含不支持的路径。")
                if entry.isfile():
                    path.parent.mkdir(exist_ok=True, parents=True)
                    with files.extractfile(entry) as src:
                        path.write_bytes(src.read())
        if archive.wait() != 0 or not (dest / "server/main.py").exists():
            raise RuntimeError("需要包含迭代一提交的完整 Git 仓库。")


def prepare(client):
    def post(resource, **values):
        return checked(client.post(resource, json=values), 201)

    owner = checked(client.get("session"))["learnerId"]
    lib = post("libraries", name="合成操作系统讲义")["id"]
    scope = post("paths", topic="操作系统", goal="", libraryIds=[lib])["id"]
    update = {
        "topic": "操作系统",
        "goal": "",
        "revision": 1,
        "libraryIds": [lib],
        "modules": [{"title": "就绪与阻塞", "points": [{"name": "进程调度", "type": "概念"}]}],
    }
    path = checked(client.put(f"paths/{scope}", json=update))
    point = path["modules"][0]["points"][0]["id"]
    url = f"libraries/{lib}/documents"
    original = make_pdf(8, STATEMENT)
    material = checked(
        client.post(url, files={"file": ("lesson.pdf", original, "application/pdf")}), 201
    )
    turns = events(client, scopeId=scope, pointId=point, question="scheduler")
    assert turns[-1][1]["status"] == "DEGRADED"  # Explicit offline mode with a real excerpt.
    reference = next(r for kind, r in turns if kind == "citation" and r.get("page") == 8)
    assert reference["versionId"] == material["versionId"]
    checked(
        client.post(
            url,
            data={"documentId": material["documentId"]},
            files={"file": ("lesson.pdf", make_pdf(10, STATEMENT), "application/pdf")},
        ),
        201,
    )
    account_card = post(
        f"paths/{scope}/cards",
        kind="SHORT",
        pointId=point,
        stem="先来先服务的英文缩写是什么？",
        correctAnswer="FCFS",
    )
    attempt = account_card["attemptId"]
    saved = checked(client.post("attempts/submit", json={"attemptId": attempt, "answer": "RR"}))
    assert saved["mastery"] == 0 and saved["dueAt"]
    return owner, scope, reference, attempt, saved


def check_records(client, owner, scope, ref, attempt, saved):
    assert checked(client.get("session"))["learnerId"] == owner
    point = checked(client.get(f"paths/{scope}"))["modules"][0]["points"][0]
    assert point["mastery"] == 0 and point["dueAt"] == saved["dueAt"] and point["roundId"]
    latest = checked(client.post(f"paths/{scope}/search", json={"query": "scheduler"}))
    assert latest["hits"][0]["page"] == 10
    entry = checked(client.get("tutor/citations/" + ref["citationId"]))
    assert entry["historical"] and entry["page"] == 8 and STATEMENT in entry["text"]
    result = checked(client.post("attempts/submit", json={"attemptId": attempt, "answer": "RR"}))
    assert result == saved


def upgrade(client, db, old):
    with service(client, db, None, root=old):
        data = prepare(client)
        check_records(client, *data)
    owner, scope, ref, attempt, _ = data
    print("迭代一已保存个人路径、0 分作答、待复习轮次、旧版第 8 页引用和新版第 10 页。")
    endpoint = "tutor/citations/" + ref["citationId"]
    credentials = {"username": "migration-test", "password": secrets.token_urlsafe(22) + "xY5!"}
    with (
        service(client, db, None),
        httpx.Client(base_url=client.base_url, trust_env=False, timeout=30) as outsider,
    ):
        check_records(client, *data)
        checked(outsider.get("session"))
        first = checked(
            outsider.post(
                "auth/register",
                json={**credentials, "username": "first-user", "displayName": "首个注册人"},
            ),
            201,
        )
        assert not first["canClaim"] and first["learnerId"] != owner
        assert checked(outsider.get("paths")) == {"items": []}
        assert outsider.get(endpoint).status_code == 410
        assert outsider.get(f"attempts/{attempt}").status_code == 403
        # Same browser plus credentials without an explicit choice is still insufficient.
        current = checked(
            client.post("auth/register", json={**credentials, "displayName": "旧空间持有人"}), 201
        )
        assert current["learnerId"] != owner and current["canClaim"]
        assert checked(client.get("paths")) == {"items": []}
        assert client.get(f"paths/{scope}").status_code == 403
        assert client.post("auth/claim", json={"confirm": False}).status_code == 422
        assert client.post("auth/claim", json={"confirm": True, "learnerId": owner}).status_code == 422
        assert (
            client.post(
                "auth/claim", headers={"X-MP-Learner": owner}, json={"confirm": True}
            ).status_code
            == 409
        )
        result = checked(client.post("auth/claim", json={"confirm": True}))
        assert result["learnerId"] == owner and result["canClaim"] is False
        assert client.post("auth/claim", json={"confirm": True}).status_code == 409
        check_records(client, *data)
        assert outsider.get(endpoint).status_code == 410
        checked(client.post("auth/logout"))
        assert client.get(f"attempts/{attempt}").status_code == 403
    with service(client, db, None):
        checked(client.post("auth/login", json=credentials))
        check_records(client, *data)
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        for name in ["answers", "review_rounds", "progress"]:
            assert conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone() == (1,)
    print("通过 · 真实 M2 升级、先注册者隔离、明示认领、会话切换、重启与原判分幂等。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=ROOT, help="含 M2 发布历史的 Git 仓库")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        old = base / "release"
        previous_release(old, args.repository)
        with free_address() as address:
            url = address + "/api/v1/"
        with httpx.Client(base_url=url, trust_env=False, timeout=30) as client:
            upgrade(client, base / "upgrade.sqlite3", old)


if __name__ == "__main__":
    main()
