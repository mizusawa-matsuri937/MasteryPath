"""Opt-in DeepSeek acceptance with synthetic input and a shared API request counter."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import httpx
from make_handouts import make_pdf
from smoke_space import checked, free_address, service

SENTENCE = "The scheduler selects a ready task."
QUESTION = "请根据讲义简要回答，scheduler 从什么状态的任务中挑选下一项？请引用原文。"


def events(client, **payload):
    result, name, first = [], "", None
    started = time.monotonic()
    with client.stream("POST", "tutor/ask", json=payload) as r:
        assert r.status_code == 200, r.status_code
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line[6:].strip()
            if line.startswith("data:"):
                data = json.loads(line[5:].strip())
                if name == "delta" and first is None and data["text"].strip():
                    first = time.monotonic() - started
                result.append((name, data))
    assert result and result[0][0] == "start" and result[-1][0] in {"done", "error"}, [
        n for n, _ in result
    ]
    print(
        "导师",
        result[0][1].get("retrieval"),
        result[-1][1].get("status"),
        "首字",
        round(first, 3) if first else "无",
        "共",
        round(time.monotonic() - started, 3),
        "秒",
    )
    return result


def attempt_answer(card):
    assert {"correctAnswer", "explanation", "learnerId"}.isdisjoint(card)
    if card["kind"] == "SINGLE":
        return card["options"][0]["label"]
    return "先找到就绪队列中能够运行的任务，再按调度策略分配时间片。"


def exercise(db, client):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from deploy.backup import daily, restore, verify

    def get(path):
        return checked(client.get(path))

    def post(path, expected=200, **data):
        return checked(client.post(path, json=data), expected)

    def upload(page, document=None):
        pdf = make_pdf(page, SENTENCE)
        r = client.post(
            f"libraries/{library}/documents",
            data={"documentId": document} if document else {},
            files={"file": ("lecture.pdf", pdf, "application/pdf")},
        )
        row = checked(r, 201)
        assert row["status"] == "READY"
        return row

    with service(client, db, None, deepseek=True):
        learner = get("session")["learnerId"]
        path = post("paths", 201, topic="操作系统", goal="理解进程调度和内存管理。", libraryIds=[])
        scope = path["id"]
        draft = post("maps/draft", scopeId=scope)
        assert draft["revision"] == path["revision"] and draft["scopeId"] == scope
        assert 3 <= len(draft["modules"]) <= 6
        for module in draft["modules"]:
            assert module["title"].strip() and 2 <= len(module["points"]) <= 5
            assert all(
                p["name"].strip() and p["type"] in {"记忆", "流程", "概念", "设计"}
                for p in module["points"]
            )
        assert get(f"paths/{scope}") == path
        print("地图草稿已校验，尚未保存", len(draft["modules"]), "个模块")
        library = post("libraries", 201, name="讲义")["id"]
        original = upload(8)
        modules = draft["modules"]
        modules[0]["points"][0].update(name="进程调度", type="概念")
        changed = checked(
            client.put(
                f"paths/{scope}",
                json={
                    "topic": path["topic"],
                    "goal": path["goal"],
                    "revision": path["revision"],
                    "modules": modules,
                    "libraryIds": [library],
                },
            )
        )
        point = changed["modules"][0]["points"][0]["id"]
        pair = {"scopeId": scope, "pointId": point}
        response = events(client, scopeId=scope, question=QUESTION)
        assert response[0][1]["pointId"] == point and response[0][1]["retrieval"] == "HIT"
        assert response[-1][1]["status"] == "COMPLETE"
        answer = "".join(item["text"] for name, item in response if name == "delta")
        refs = [item for name, item in response if name == "citation"]
        print("合成问题的回答", answer[:250], "引用数", len(refs))
        assert refs and ("就绪" in answer or "ready" in answer.lower())
        ref = next(r for r in refs if r["page"] == 8 and r["versionId"] == original["versionId"])
        uri = "tutor/citations/" + ref["citationId"]
        assert SENTENCE in get(uri)["text"]
        assert not get(uri)["historical"]
        with httpx.Client(base_url=client.base_url, trust_env=False) as other:
            checked(other.get("session"))
            refused = other.get(uri)
            # UC-08 deliberately conceals whether the citation exists. Only a generic error may leave the server.
        assert refused.status_code == 410 and SENTENCE not in refused.text
        assert refused.json() == {"code": "SOURCE_UNAVAILABLE", "message": "来源不可用。"}
        second = upload(10, original["documentId"])
        historical = get(uri)
        assert historical["historical"] and historical["page"] == 8 and SENTENCE in historical["text"]
        updated = events(client, **pair, question=QUESTION)
        assert any(
            name == "citation" and row.get("page") == 10 and row["versionId"] == second["versionId"]
            for name, row in updated
        )
        assert all(
            row.get("versionId") != original["versionId"] for name, row in updated if name == "citation"
        )
        assert get("reviews")["items"] == []
        open_card = post("practice", 201, **pair, kind="OPEN")
        assert open_card["kind"] == "OPEN"
        open_result = post(
            "attempts/submit", attemptId=open_card["attemptId"], answer=attempt_answer(open_card)
        )
        assert open_result["result"] == "ungraded" and get("reviews")["items"] == []
        with sqlite3.connect(db) as conn:
            for table in ("progress", "review_rounds"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        run = post("coach/runs", **pair)
        assert run["status"] == "RUNNING" and run["stepCount"] == 0
        rid = run["runId"]
        for _ in range(6):
            run = post(f"coach/runs/{rid}/step", expectedStep=run["stepCount"])
            print(
                "教练",
                run["stepCount"],
                run["status"],
                run.get("reason"),
                [s["action"] for s in run["steps"]],
            )
            if run["status"] != "RUNNING":
                break
        assert run["status"] == "WAITING_ANSWER"
        quiz = run["pendingCard"]
        recovered = post("coach/runs", **pair)
        assert recovered["runId"] == rid and recovered["pendingCard"] == quiz
        assert recovered["stepCount"] == run["stepCount"]
        attempt_id = quiz["attemptId"]
        submit = {"attemptId": attempt_id, "answer": attempt_answer(quiz)}
        feedback = post("attempts/submit", **submit)
        assert feedback == post("attempts/submit", **submit)
        observed = get(f"coach/runs/{rid}")
        assert observed["status"] != "WAITING_ANSWER" and observed["stepCount"] == run["stepCount"]
        assert observed["steps"][-1]["feedback"] == feedback
        if observed["status"] == "RUNNING":
            assert post(f"coach/runs/{rid}/stop")["status"] == "STOPPED"
        assert feedback["result"] in {"correct", "incorrect"} and feedback["dueAt"]
        print("教练等待恢复与观察通过", feedback["result"], feedback["mastery"])
        snapshot = daily(db, db.parent / "snapshots")
        manifest = verify(snapshot)
        assert manifest["summary"]["counts"]["answers"] == 2
        assert manifest["summary"]["counts"]["scheduled"] == 1
        assert manifest["summary"]["counts"]["tutor_citations"] >= 2
        # The original remains in place and receives an additional path after the snapshot.
        post("paths", 201, topic="备份后的新增记录", goal="", libraryIds=[])
        assert len(get("paths")["items"]) == 2
    db = db.parent / "restored.sqlite3"
    assert restore(snapshot, db) == manifest["summary"]
    with service(client, db, None):
        assert len(get("paths")["items"]) == 1
        assert get("session")["learnerId"] == learner
        assert get(f"attempts/{attempt_id}")["feedback"] == feedback
        assert get(f"coach/runs/{rid}")["steps"][-1]["feedback"] == feedback
        assert get(f"paths/{scope}")["revision"] == changed["revision"]
        assert get(uri)["historical"]
        history = checked(client.get("tutor/history", params=pair))["items"]
        assert len(history) >= 2
        assert "items" in get("reviews")
        offline = events(client, **pair, question=QUESTION)
        assert offline[-1][1]["status"] in {"DEGRADED", "INCOMPLETE"}
        with sqlite3.connect(db) as conn:
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            assert conn.execute("SELECT count(*) FROM answers").fetchone()[0] == 2
            assert conn.execute("SELECT count(*) FROM review_rounds").fetchone()[0] == 1
        print("在线备份恢复至新库，无模型重启后仍可查询问答、引用、练习、复习与教练历史")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--deepseek", action="store_true", required=True, help="将合成样例发给已授权的 DeepSeek 服务"
    )
    parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        with free_address() as address:
            url = address + "/api/v1/"
        with httpx.Client(base_url=url, timeout=55, trust_env=False) as client:
            exercise(Path(tmp) / "learning.sqlite3", client)


if __name__ == "__main__":
    main()
