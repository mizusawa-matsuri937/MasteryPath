"""M2 tutor and coach integration with real scopes, records, authorization and grading."""

import json
import sqlite3
from datetime import timedelta

from fastapi.testclient import TestClient

from learning.tutor import shared
from server.main import create_app

from .test_personal import CORRECT, EVENING, Clock, build_path, self_card, submit
from .test_space import PREFIX, api, start, upload


def as_events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    result = []
    for packet in response.text.strip().split("\n\n"):
        lines = dict(s.split(": ", 1) for s in packet.splitlines())
        result.append((lines["event"], json.loads(lines["data"])))
    return result


def test_real_sources_sse_chunks_retention_and_authority(tmp_path, monkeypatch):
    """The model stream alone is controlled. A split, invalid marker must never become a citation."""
    monkeypatch.delenv("MP_EMBED_BASE_URL", raising=False)
    monkeypatch.delenv("MP_EMBED_MODEL", raising=False)
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    clock = Clock(EVENING)
    dbfile = tmp_path / "source.sqlite3"
    calls = []

    def streamed(self, messages, **kw):
        calls.append(messages)
        yield "就绪任务["
        yield "1]。另一个标记["
        yield "9]。"

    monkeypatch.setattr(shared.Chat, "stream", streamed)
    with TestClient(create_app(dbfile, clock=clock)) as c:
        start(c)
        scope, point = build_path(c)
        lib = api(c, "POST", "/libraries", 201, json={"name": "参考书"})["id"]
        v1 = upload(c, lib, "notes.txt", "进程调度选择就绪任务。".encode(), "text/plain")
        url = f"/paths/{scope}"
        base = api(c, "GET", url)
        update = {
            "topic": base["topic"],
            "goal": base["goal"],
            "libraryIds": [lib],
            "revision": base["revision"],
            "modules": [
                {
                    "id": base["modules"][0]["id"],
                    "title": "进程",
                    "points": [{"id": point, "name": "进程调度", "type": "概念", "active": True}],
                }
            ],
        }
        first = api(c, "PUT", url, json=update)
        stream = as_events(
            c.post(PREFIX + "/tutor/ask", json={"scopeId": scope, "question": "进程调度"})
        )
        assert (
            stream[0][0] == "start"
            and stream[0][1]["pointId"] == point
            and stream[0][1]["retrieval"] == "HIT"
        )
        assert stream[-1][0] == "done" and stream[-1][1]["status"] == "COMPLETE"
        text = "".join(r["text"] for n, r in stream if n == "delta")
        assert "[1]" in text and "[9]" not in text
        refs = [r for n, r in stream if n == "citation"]
        assert (
            len(refs) == 1 and refs[0]["versionId"] == v1["versionId"] and refs[0]["name"] == "notes.txt"
        )
        citation = "/tutor/citations/" + refs[0]["citationId"]
        assert "就绪任务" in api(c, "GET", citation)["text"]
        assert "就绪任务" in json.dumps(calls[0], ensure_ascii=False)
        upload(c, lib, "notes.txt", "调度器选择可运行进程。".encode(), "text/plain", v1["documentId"])
        old = api(c, "GET", citation)
        assert old["historical"] and "就绪任务" in old["text"]
        change = {**update, "libraryIds": [], "revision": first["revision"]}
        api(c, "PUT", url, json=change)
        assert api(c, "DELETE", f"/libraries/{lib}", 409)["code"] == "LIBRARY_IN_USE"
        cookies = dict(c.cookies)
    clock.time += timedelta(days=31)
    with TestClient(create_app(dbfile, clock=clock)) as fresh:
        fresh.cookies.update(cookies)
        history_url = f"/tutor/history?scopeId={scope}&pointId={point}"
        retained = api(fresh, "GET", history_url)["items"]
        assert len(retained) == 1 and retained[0]["text"] == text
        assert api(fresh, "GET", citation)["historical"]
        with sqlite3.connect(dbfile) as con:
            con.execute("DELETE FROM version_originals WHERE version_id=?", (v1["versionId"],))
        assert api(fresh, "GET", citation, 410)["code"] == "SOURCE_UNAVAILABLE"
        no_source = api(fresh, "GET", history_url)["items"][0]
        assert no_source["text"] == "" and not no_source["citations"]


def test_tutor_and_coach_share_a_rolling_quota_without_blocking_submission(tmp_path, monkeypatch):
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("MP_LLM_MODEL", raising=False)
    clock = Clock(EVENING)
    dbfile = tmp_path / "rates.sqlite3"
    with TestClient(create_app(dbfile, clock=clock)) as c:
        start(c)
        scope, point = build_path(c)
        card = self_card(c, scope, point)
        pair = {"scopeId": scope, "pointId": point}
        run = api(c, "POST", "/coach/runs", json=pair)
        assert run["stepCount"] == 0
        for i in range(9):
            messages = as_events(
                c.post(PREFIX + "/tutor/ask", json={**pair, "question": f"调度与队列的关系 {i}"})
            )
            assert messages[-1][1]["status"] == "DEGRADED"
        assert api(c, "POST", "/coach/runs", json=pair)["runId"] == run["runId"]
        clock.time += timedelta(seconds=59, milliseconds=999)
        rate = api(c, "POST", "/tutor/ask", 429, json={**pair, "question": "限流边界"})
        assert rate["code"] == "RATE_LIMITED"
        assert submit(c, card, CORRECT)["result"] == "correct"
        assert api(c, "POST", f"/coach/runs/{run['runId']}/stop")["status"] == "STOPPED"
        clock.time += timedelta(milliseconds=1)
        again = as_events(c.post(PREFIX + "/tutor/ask", json={**pair, "question": "限流结束"}))
        assert again[-1][1]["status"] == "DEGRADED"


def test_coach_last_question_with_a_missed_observation_and_ungraded_answer(tmp_path, monkeypatch):
    """Control the action choices only. Grade, issue, persist, retry and observe through real HTTP routes."""
    from learning.coach import decision, observe

    n_calls = []

    def choose(session, ctx, chat, check):
        assert chat is not None
        check()
        n = len(ctx.history) + 1
        n_calls.append(n)
        if n in (3, 6, 9, 12):
            question = {
                "kind": "OPEN" if n == 9 else "SHORT",
                "stem": f"第 {n} 问，请写出轮转调度的完整英文名称。",
                "options": [],
                "correctAnswer": CORRECT,
                "explanation": "按时间片轮流调度。",
            }
            return decision.Decision("QUIZ", "尝试回答。", question)
        return decision.Decision("HINT" if n == 7 else "EXPLAIN", "考虑处理器的时间分配。")

    monkeypatch.setattr(decision, "decide", choose)
    clock = Clock(EVENING)
    dbfile = tmp_path / "coach.sqlite3"
    failed = []

    def observer(db, event):
        observed = observe(db, event)
        if not failed:
            failed.append(event["attemptId"])
            raise RuntimeError("observer crashed after write")
        return observed

    with TestClient(create_app(dbfile, clock=clock, observe=observer)) as c:
        start(c)
        scope, point = build_path(c)
        pair = {"scopeId": scope, "pointId": point}
        run = api(c, "POST", "/coach/runs", json=pair)
        base = f"/coach/runs/{run['runId']}"
        api(c, "POST", base + "/step", 422, json={})
        for n in range(1, 13):
            clock.time += timedelta(seconds=8)
            action = {"expectedStep": n - 1}
            run = api(c, "POST", base + "/step", json=action)
            assert run["stepCount"] == n and len(run["steps"]) == n
            assert api(c, "POST", base + "/step", json=action) == run
            if n not in (3, 6, 9, 12):
                assert run["status"] == "RUNNING"
                continue
            assert run["status"] == "WAITING_ANSWER"
            assert api(c, "POST", "/coach/runs", json=pair) == run
            assert api(c, "POST", base + "/step", json={"expectedStep": n}) == run
            aid = run["pendingCard"]["attemptId"]
            assert run["pendingCard"] == run["steps"][-1]["card"]
            if n == 12:
                assert run["consecutiveWrong"] == 2
                with sqlite3.connect(dbfile) as db:
                    db.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON coach_outbox
                                  BEGIN SELECT RAISE(ABORT,'fail'); END""")
                submit(c, aid, "FCFS", 503)
                assert api(c, "GET", base) == run
                with sqlite3.connect(dbfile) as db:
                    db.execute("DROP TRIGGER fail_event")
            feedback = submit(c, aid, "FCFS")
            assert feedback["result"] == ("ungraded" if n == 9 else "incorrect")
            if n == 3:
                with sqlite3.connect(dbfile) as db:
                    assert db.execute("SELECT status FROM coach_runs").fetchone()[0] == "WAITING_ANSWER"
                    assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 1
            after = api(c, "GET", base)
            assert after["consecutiveWrong"] == {3: 1, 6: 2, 9: 2, 12: 3}[n]
            assert after["stepCount"] == n
            assert after["steps"][-1]["feedback"] == feedback
            assert submit(c, aid, "FCFS") == feedback and api(c, "GET", base) == after
        assert after["status"] == "STOPPED" and after["reason"] == "THREE_WRONG"
        assert api(c, "POST", base + "/step", json={"expectedStep": 12}) == after
        assert n_calls == list(range(1, 13))
        with sqlite3.connect(dbfile) as db:
            assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 4
            assert db.execute("SELECT count(*) FROM review_rounds").fetchone()[0] == 3
            assert (
                db.execute("SELECT count(*) FROM coach_steps WHERE result IS NOT NULL").fetchone()[0]
                == 4
            )
            assert db.execute("SELECT count(*) FROM coach_steps").fetchone()[0] == 12
