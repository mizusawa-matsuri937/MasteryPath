"""DeepSeek 与合成反例对照。人工核验语义，脚本仅校验流、状态及定位。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from tests.learning.probe_cli import options

from .probe import API, application


def run(client):
    assert client.get(API + "/session").is_success
    samples = json.loads(Path(__file__).with_name("grounding.json").read_text(encoding="utf-8"))
    for sample in samples:

        def post(route, **kwargs):
            response = client.post(API + route, **kwargs)
            assert response.is_success, response.status_code
            return response.json()

        library = post("/libraries", json={"name": "对照样例"})["id"]
        path = post("/paths", json={"topic": sample["topic"], "libraryIds": [library]})
        source = post(
            f"/libraries/{library}/documents",
            files={"file": ("source.txt", sample["text"].encode(), "text/plain")},
        )
        saved = client.put(
            API + "/paths/" + path["id"],
            json={
                "revision": 1,
                "topic": sample["topic"],
                "goal": "",
                "libraryIds": [library],
                "modules": [{"title": "概念", "points": [{"name": sample["topic"], "type": "概念"}]}],
            },
        )
        assert saved.is_success
        response = client.post(
            API + "/tutor/ask", json={"scopeId": path["id"], "question": sample["question"]}
        )
        events = [
            (l[0][7:], json.loads(l[1][6:]))
            for l in [x.splitlines() for x in response.text.strip().split("\n\n")]
        ]
        assert events[-1][0] == "done" and events[-1][1]["status"] == "COMPLETE"
        body = "".join(payload["text"] for name, payload in events if name == "delta")
        refs = [v for name, v in events if name == "citation"]
        print(sample["topic"], "→", body)
        print("对照要点", sample["expected"], "反例", sample["counterexample"])
        assert refs and all(r["versionId"] == source["versionId"] for r in refs)
        assert (
            client.get(API + "/tutor/citations/" + refs[0]["citationId"]).json()["text"]
            == sample["text"]
        )


if __name__ == "__main__":
    options(requires_chat=True)
    with (
        TemporaryDirectory() as tempdir,
        TestClient(application(Path(tempdir) / "probe.sqlite3")) as client,
    ):
        run(client)
