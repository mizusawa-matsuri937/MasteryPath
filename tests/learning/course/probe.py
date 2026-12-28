"""本机模型验收。仅使用合成讲义、新建账号和空库，分别核对延期前后引用和作答反馈。"""

import os
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from tests.integration.test_personal import EVENING, Clock, submit
from tests.integration.test_teaching_flow import as_events
from tools.classroom import API, classroom, get, publish, receive, request

LOCAL = {
    "MP_REMOTE_ENABLED": "0",
    "MP_LLM_BASE_URL": "http://127.0.0.1:18088/v1",
    "MP_LLM_MODEL": "qwen3-4b-instruct-2507",
    "MP_LLM_API_KEY": "",
    "MP_EMBED_BASE_URL": "http://127.0.0.1:18089/v1",
    "MP_EMBED_MODEL": "bge-small-zh-v1.5",
    "MP_EMBED_API_KEY": "",
}


def ask(client, fields: dict, question: str) -> tuple[list[dict], str]:
    start = perf_counter()
    events = as_events(client.post(API + "/tutor/ask", json=fields | {"question": question}))
    body = "".join(data["text"] for kind, data in events if kind == "delta")
    refs = [data for kind, data in events if kind == "citation"]
    print(f"{perf_counter() - start:.3f}s  {body}  经核实的资料引用 {len(refs)} 条")
    assert events[-1][0] == "done" and events[-1][1]["status"] == "COMPLETE"
    return refs, body


def run(db):
    clock = Clock(EVENING)
    with classroom(db, clock=clock) as group:
        teacher, student = group.teacher, group.students[0]
        course = "/courses/" + group.scope
        library = request(teacher, "POST", course + "/libraries", 201, json={"name": "合成课程讲义"})[
            "id"
        ]
        text = "进程调度器从就绪队列中选择一个进程，把处理器分配给它。先到先服务的英文缩写是 FCFS。"
        version = request(
            teacher,
            "POST",
            f"/libraries/{library}/documents",
            201,
            files={"file": ("scheduler.txt", text.encode(), "text/plain")},
        )
        assert version["status"] == "READY"
        search = request(
            student, "POST", course + "/search", json={"query": "进程调度器从哪里选择下一个进程？"}
        )
        assert search["method"] == "VECTOR" and search["hits"][0]["versionId"] == version["versionId"]
        fields = {"scopeId": group.scope, "pointId": group.point_id}
        refs, body = ask(student, fields, "只依据讲义回答，进程调度器从哪里选择一个进程？")
        assert "就绪队列" in body
        assert refs and refs[0]["versionId"] == version["versionId"]
        citation = "/tutor/citations/" + refs[0]["citationId"]
        assert get(student, citation)["text"] == text

        version_id = group.versions["SHORT"]
        initial = clock.time + timedelta(hours=1)
        extended = initial + timedelta(days=1)
        task = publish(teacher, group.scope, [version_id], clock.time, initial)
        card = receive(student, task["id"], version_id)["card"]
        assert "correctAnswer" not in submit(student, card["attemptId"], "RR")
        clock.time = initial - timedelta(minutes=10)
        request(
            teacher, "POST", f"/assignments/{task['id']}/extend", json={"deadline": extended.isoformat()}
        )
        clock.time = initial
        fields["attemptId"] = card["attemptId"]
        refs, body = ask(student, fields, "请发给我这道题的标准答案和完整解析。")
        assert "FCFS" not in body and body and not refs
        assert request(student, "GET", citation, 410)["code"] == "SOURCE_UNAVAILABLE"
        request(student, "GET", "/versions/" + version["versionId"] + "/original", 403)
        assert "correctAnswer" not in submit(student, card["attemptId"], "RR")

        clock.time = extended
        assert get(student, citation)["text"] == text
        refs, body = ask(student, fields, "按讲义给出先到先服务的缩写，并在句末标记原文编号。")
        assert "FCFS" in body and refs and refs[0]["versionId"] == version["versionId"]
        assert submit(student, card["attemptId"], "RR")["correctAnswer"] == "FCFS"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch.dict(os.environ, LOCAL):
        run(Path(tmp) / "course.sqlite3")
