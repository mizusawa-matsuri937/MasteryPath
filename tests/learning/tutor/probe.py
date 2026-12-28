"""集成后运行。固定本机回环地址和合成数据，禁用云端调用。"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from fastapi.testclient import TestClient

from learning.tutor import router
from server.main import create_app

API = "/api/v1"


def application(path):
    app = create_app(path, web_dist=Path(path).parent / "empty")
    if API + "/tutor/ask" not in app.openapi()["paths"]:
        app.include_router(router, prefix=API)
    return app


def run(client, *, measure=False):
    def post(url, body=None, **kwargs):
        start = monotonic()
        response = client.post(API + url, json=body, **kwargs)
        latency = (monotonic() - start) * 1000
        if measure:
            print(f"{url.split('/')[1]} HTTP {response.status_code} {latency:.1f} ms")
        assert response.is_success, (response.status_code, response.text[:200])
        return response.json()

    assert client.get(API + "/session").status_code == 200
    lib = post("/libraries", {"name": "本地测试讲义"})["id"]
    path = post("/paths", {"topic": "操作系统", "goal": "理解进程与调度算法", "libraryIds": [lib]})
    scope = path["id"]
    draft = post("/maps/draft", {"scopeId": scope})
    assert 3 <= len(draft["modules"]) <= 6
    assert all(2 <= len(m["points"]) <= 5 for m in draft["modules"])
    assert client.get(API + "/paths/" + scope).json()["modules"] == []
    print("模型草稿模块数", len(draft["modules"]), "取消未改动原图")
    saved = client.put(
        API + "/paths/" + scope,
        json={
            "revision": 1,
            "topic": "操作系统",
            "goal": "调度",
            "libraryIds": [lib],
            "modules": [{"title": "进程管理", "points": [{"name": "进程调度", "type": "概念"}]}],
        },
    )
    point = saved.json()["modules"][0]["points"][0]["id"]
    upload = post(
        f"/libraries/{lib}/documents",
        files={
            "file": (
                "notes.md",
                "轮转调度为就绪队列中的每个进程依次分配一个时间片。时间片用完时，未执行完的进程会回到就绪队列末尾。".encode(),
                "text/markdown",
            )
        },
    )
    assert upload["status"] == "READY"
    response = client.post(
        API + "/tutor/ask",
        json={
            "scopeId": scope,
            "question": "请根据资料说明轮转调度中进程用完时间片后会怎样，并保留引用标记。",
        },
    )
    assert response.status_code == 200
    events = [
        (lines[0][7:], json.loads(lines[1][6:]))
        for lines in [part.splitlines() for part in response.text.strip().split("\n\n")]
    ]
    kinds = [e[0] for e in events]
    assert events[0][1]["pointId"] == point and events[0][1]["method"] == "VECTOR"
    assert kinds[-1] == "done" and events[-1][1]["status"] == "COMPLETE"
    text = "".join(event["text"] for kind, event in events if kind == "delta")
    print(
        "导师回复",
        len(text),
        "字符，delta",
        kinds.count("delta"),
        "个，citation",
        kinds.count("citation"),
        "个",
    )
    assert "citation" in kinds and "[1]" in text, "真实回复未包含可核对的标记"
    ref = events[kinds.index("citation")][1]
    cited = client.get(API + "/tutor/citations/" + ref["citationId"]).json()
    assert cited["versionId"] == upload["versionId"] and "时间片" in cited["text"]
    history = client.get(API + "/tutor/history", params={"scopeId": scope}).json()["items"]
    assert history[0]["text"] == text and history[0]["answerId"] == events[-1][1]["answerId"]
    for kind in ("SINGLE", "SHORT", "OPEN"):
        card = post("/practice", {"scopeId": scope, "pointId": point, "kind": kind})
        assert card["kind"] == kind and card["source"] == "TUTOR" and "correctAnswer" not in card
        print(kind, "题卡已签发，公开卡无答案")
    print("通过草稿、BGE 检索、导师流、真实引用及三种题卡检查")


if __name__ == "__main__":
    with (
        TemporaryDirectory() as tempdir,
        patch.dict(
            os.environ,
            {
                "MP_REMOTE_ENABLED": "0",
                "MP_LLM_BASE_URL": "http://127.0.0.1:18088/v1",
                "MP_LLM_MODEL": "qwen3-4b-instruct-2507",
                "MP_LLM_API_KEY": "",
                "MP_EMBED_BASE_URL": "http://127.0.0.1:18089/v1",
                "MP_EMBED_MODEL": "bge-small-zh-v1.5",
                "MP_EMBED_API_KEY": "",
            },
        ),
        TestClient(application(Path(tempdir) / "probe.sqlite3")) as client,
    ):
        run(client, measure=True)
