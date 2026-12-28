"""整合 DEV-005 后验证生成题报错、错误答案拒绝、复核与重新签发。"""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from learning.providers.remote import ProviderError

from .probe import API, application

SAMPLE = {
    "kind": "SHORT",
    "stem": "先来先服务算法的英文缩写是什么？请仅写四个大写英文字母。",
    "options": [],
    "correctAnswer": "FCFS",
    "explanation": "先来先服务按就绪先后排序。",
    "direction": "思考算法的英文全称。",
}


class IndependentSolver:
    def __init__(self):
        self.down = False

    def complete(self, messages, **kwargs):
        prompt = json.loads(messages[-1]["content"])
        if "选项" in prompt:
            assert set(prompt) == {"题干", "知识点", "选项", "题型"} and prompt["题型"] == "SHORT"
            assert "FCFS" not in str(prompt) and "XXXXX" not in str(prompt)
            if self.down:
                raise ProviderError("MODEL_UNAVAILABLE")
            return '{"answer":"FCFS"}'
        return json.dumps(SAMPLE, ensure_ascii=False)


def run(client, stranger, solver=None):
    def post(route, status=200, **payload):
        response = client.post(API + route, json=payload)
        assert response.status_code == status, (route, response.status_code, response.text[:150])
        return response.json()

    assert client.get(API + "/session").is_success and stranger.get(API + "/session").is_success
    scope = post("/paths", 201, topic="操作系统")["id"]
    saved = client.put(
        API + "/paths/" + scope,
        json={
            "revision": 1,
            "topic": "操作系统",
            "goal": "",
            "libraryIds": [],
            "modules": [{"title": "调度", "points": [{"name": "进程调度", "type": "概念"}]}],
        },
    )
    point = saved.json()["modules"][0]["points"][0]["id"]
    request = {"scopeId": scope, "pointId": point, "kind": "SHORT"}
    original = post("/practice", 201, **request)
    if solver:
        again = post("/practice", 201, **request)
        assert (
            again["attemptId"] != original["attemptId"]
            and again["cardVersion"] == original["cardVersion"]
        )
        post("/attempts/submit", attemptId=again["attemptId"], answer="X")
    report = post(
        "/feedback/report", 201, attemptId=original["attemptId"], reason="请明确作答格式并复核答案"
    )
    assert report["quarantined"] and report["version"] == original["cardVersion"]
    path = f"/feedback/reports/{report['id']}"
    attempt = f"/attempts/{original['attemptId']}"
    assert stranger.get(API + "/feedback/reports").json()["items"] == []
    assert stranger.post(API + path + "/correct", json=SAMPLE).status_code == 403
    assert stranger.post(API + path + "/review", json={}).status_code == 403
    assert post(attempt + "/retry", 409)["code"] == "CARD_UNAVAILABLE"
    if solver:
        assert post("/practice", 409, **request)["code"] == "CARD_REPORTED"
        assert post(f"/attempts/{again['attemptId']}/retry", 409)["code"] == "CARD_UNAVAILABLE"
    assert post(path + "/review", 409)["code"] == "CORRECTION_REQUIRED"
    wrong = {**SAMPLE, "correctAnswer": "XXXXX"}
    assert post(path + "/correct", **wrong)["status"] == "CORRECTED"
    assert post(path + "/review", 409)["code"] == "REVIEW_CONFLICT"
    assert post(attempt + "/retry", 409)["code"] == "CARD_UNAVAILABLE"
    post(path + "/correct", **SAMPLE)
    if solver:
        solver.down = True
        assert post(path + "/review", 503)["code"] == "MODEL_UNAVAILABLE"
        assert post(attempt + "/retry", 409)["code"] == "CARD_UNAVAILABLE"
        solver.down = False
    restored = post(path + "/review")
    assert restored["status"] == "RESOLVED" and not restored["quarantined"]
    revised = post(attempt + "/retry", 201)
    assert revised["cardVersion"] == restored["replacementVersion"] != original["cardVersion"]
    assert revised["stem"] == SAMPLE["stem"] and "correctAnswer" not in revised
    assert post("/attempts/submit", attemptId=revised["attemptId"], answer="FCFS")["result"] == "correct"
    assert client.get(API + attempt).json()["card"]["status"] == "RETIRED"
    assert post(path + "/review", 409)["code"] == "REPORT_CLOSED"
    print("通过本人报错、越权拒绝、暂停推荐、冲突保留、复算通过、旧版保留和新卡交卷")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--qwen", action="store_true", help="调用已启动的本机 Qwen，默认用固定测试输入")
    args = parser.parse_args()
    with (
        TemporaryDirectory() as tempdir,
        patch.dict(
            os.environ,
            {
                "MP_REMOTE_ENABLED": "0",
                "MP_LLM_BASE_URL": "http://127.0.0.1:18088/v1",
                "MP_LLM_MODEL": "qwen3-4b-instruct-2507",
                "MP_LLM_API_KEY": "",
                "MP_EMBED_BASE_URL": "",
                "MP_EMBED_MODEL": "",
            },
        ),
    ):
        path = Path(tempdir) / "probe.sqlite3"
        with TestClient(application(path)) as client, TestClient(application(path)) as stranger:
            if args.qwen:
                run(client, stranger)
            else:
                test_solver = IndependentSolver()
                with patch("learning.tutor.shared.get_chat", return_value=test_solver):
                    run(client, stranger, test_solver)
