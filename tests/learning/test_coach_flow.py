"""在真实数据库、签发、提交和教练上验证工作流。普通 pytest 仅替换模型输出。"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from learning.coach import routes
from learning.providers.remote import ProviderError
from learning.tutor import shared
from server.main import create_app

API = "/api/v1"
RUNS = f"{API}/coach/runs"
TODAY = 1_798_628_400_000


def checked(r, status=200):
    assert r.status_code == status, (r.request.url.path, r.status_code, r.text[:150])
    return r.json()


def seed(client):
    learner = checked(client.get(f"{API}/session"))["learnerId"]
    path = checked(client.post(f"{API}/paths", json={"topic": "操作系统"}), 201)
    data = {
        "topic": "操作系统",
        "goal": "说明调度器的职责",
        "libraryIds": [],
        "revision": path["revision"],
        "modules": [{"title": "进程管理", "points": [{"name": "进程调度", "type": "概念"}]}],
    }
    saved = checked(client.put(f"{API}/paths/{path['id']}", json=data))
    return learner, {"scopeId": saved["id"], "pointId": saved["modules"][0]["points"][0]["id"]}


def advance(c, run):
    return checked(c.post(f"{RUNS}/{run['runId']}/step", json={"expectedStep": run["stepCount"]}))


def submit(c, run, answer):
    return c.post(
        f"{API}/attempts/submit", json={"attemptId": run["pendingCard"]["attemptId"], "answer": answer}
    )


def probe():
    # 本机可选验收。仅连接两个独立的回环服务，不使用环境中的任何云端凭据。
    for key in list(os.environ):
        if key.startswith("MP_"):
            del os.environ[key]
    os.environ.update(MP_LLM_BASE_URL="http://127.0.0.1:18088/v1", MP_LLM_MODEL="qwen3-4b-instruct-2507")
    with TemporaryDirectory() as root:
        path = Path(root) / "space.sqlite3"
        with TestClient(create_app(path)) as c:
            _, ids = seed(c)
            run = checked(c.post(RUNS, json=ids))
            for _ in range(5):
                started = monotonic()
                run = advance(c, run)
                print(
                    f"{run['stepCount']} {run['status']} {run.get('reason', '')} {monotonic() - started:.3f}s"
                )
                assert run["status"] in {"WAITING_ANSWER", "RUNNING"}, run
                if run["status"] == "WAITING_ANSWER":
                    break
            assert run["status"] == "WAITING_ANSWER"
            cookies = dict(c.cookies)
        with TestClient(create_app(path)) as fresh:
            fresh.cookies.update(cookies)
            original = checked(fresh.get(f"{RUNS}/{run['runId']}"))
            assert original == run
            card = run["pendingCard"]
            print("题干", card["stem"])
            answer = "A" if card["kind"] == "SINGLE" else "进程调度"
            result = checked(submit(fresh, run, answer))
            assert result == checked(submit(fresh, run, answer))
            after = checked(fresh.get(f"{RUNS}/{run['runId']}"))
            assert after["steps"][-1]["feedback"] == result
            assert not after.get("pendingCard") and after["stepCount"] == run["stepCount"]
            print("重启恢复及重复提交通过", result["result"], after["status"])
            with sqlite3.connect(path) as db:
                assert db.execute("SELECT count(*) FROM answers").fetchone() == (1,)
                assert db.execute(
                    "SELECT count(*) FROM coach_steps WHERE observed_at IS NOT NULL"
                ).fetchone() == (1,)
                assert not db.execute("PRAGMA foreign_key_check").fetchall()


if __name__ == "__main__":
    probe()


class SyntheticChat:
    """仅替换模型边界。计分、题卡注册、历史、限流和事务仍由同一应用处理。"""

    def __init__(self):
        self.actions = []
        self.prompts = []
        self.cards = 0
        self.invalid_card = False

    def complete(self, messages, *, as_json, timeout, max_tokens):
        assert as_json
        self.prompts.append(messages)
        if "correctAnswer" in messages[0]["content"]:
            self.cards += 1
            if self.invalid_card:
                return '{"kind":"SINGLE","options":[]}'
            kind = self.kind
            return json.dumps(
                {
                    "kind": kind,
                    "stem": f"合成题第 {self.cards} 问，哪个状态可以分配处理器？",
                    "options": (
                        [{"label": "A", "text": "就绪"}, {"label": "B", "text": "等待外部事件"}]
                        if kind == "SINGLE"
                        else []
                    ),
                    "correctAnswer": "A" if kind == "SINGLE" else "就绪",
                    "explanation": "已具备运行所需条件，只等获得处理器。",
                    "direction": "先想想哪些任务还在等待输入。",
                },
                ensure_ascii=False,
            )
        action = self.actions.pop(0)
        if action == "TIMEOUT":
            raise ProviderError("PROVIDER_TIMEOUT")
        if action == "BAD_JSON":
            return "not json"
        self.kind = "OPEN" if action == "OPEN" else "SINGLE"
        return json.dumps(
            {
                "action": "QUIZ" if action == "OPEN" else action,
                "text": "请思考任务具备哪些条件。",
                "kind": self.kind,
            },
            ensure_ascii=False,
        )


@pytest.fixture
def model(monkeypatch):
    chat = SyntheticChat()
    monkeypatch.setattr(shared, "get_chat", lambda db: chat)
    return chat


class Clock:
    now = TODAY

    def __call__(self):
        return self.now


@contextmanager
def setup(path, **kwargs):
    clock = Clock()
    with TestClient(create_app(path, clock=clock, **kwargs)) as client:
        learner, ids = seed(client)
        yield client, clock, learner, ids


def test_last_step_quiz_real_submission_history_and_rate_limit(tmp_path, model):
    model.actions = [
        "EXPLAIN",
        "SEARCH",
        "QUIZ",
        "HINT",
        "QUIZ",
        "REVIEW",
        "QUIZ",
        "EXPLAIN",
        "QUIZ",
        "HINT",
        "REVIEW",
        "QUIZ",
    ]
    path = tmp_path / "coach.db"
    with setup(path) as (c, clock, _learner, ids):
        run = checked(c.post(RUNS, json=ids))
        url = f"{RUNS}/{run['runId']}"
        assert checked(c.post(RUNS, json=ids)) == run
        assert c.post(url + "/step").status_code == 422
        assert c.post(url + "/step", json={"expectedStep": 12}).status_code == 409
        for n in range(1, 13):
            clock.now += 7000
            previous = run
            run = advance(c, run)
            assert run["stepCount"] == len(run["steps"]) == n
            assert advance(c, previous) == run
            if n == 10:
                assert run["steps"][-1]["action"] in {"HINT", "REVIEW"}
            if n not in {3, 5, 7, 9, 12}:
                continue
            assert run["status"] == "WAITING_ANSWER"
            assert checked(c.get(url)) == checked(c.post(RUNS, json=ids)) == advance(c, run) == run
            assert "correctAnswer" not in run["pendingCard"]
            assert submit(c, run, " ").status_code == 422
            assert checked(c.get(url)) == run
            answer = "A" if n == 5 else "B"
            result = checked(submit(c, run, answer))
            assert checked(submit(c, run, answer)) == result
            run = checked(c.get(url))
            assert run["steps"][-1]["feedback"] == result and run["stepCount"] == n
            assert run["status"] == ("STOPPED" if n == 12 else "RUNNING")
            if n == 5:
                assert not run["consecutiveWrong"]
        assert run["reason"] == "THREE_WRONG" and run["consecutiveWrong"] == 3
        assert advance(c, run) == checked(c.post(url + "/stop")) == run
        assert checked(c.get(RUNS, params=ids)) == {"items": [run]}
        assert not model.actions
        with sqlite3.connect(path) as db:
            assert db.execute(
                "SELECT COUNT(*) FROM coach_steps WHERE observed_at IS NOT NULL"
            ).fetchone() == (5,)
            assert db.execute("SELECT COUNT(*) FROM answers").fetchone() == (5,)
            assert db.execute("SELECT COUNT(*) FROM review_rounds").fetchone() == (5,)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_open_questions_are_not_wrong_answers_or_review_candidates(tmp_path, model):
    model.actions = ["QUIZ", "QUIZ", "QUIZ", "OPEN", "REVIEW", "QUIZ"]
    path = tmp_path / "open.db"
    with setup(path) as (c, _clock, _learner, ids):
        run = checked(c.post(RUNS, json=ids))
        url = f"{RUNS}/{run['runId']}"
        for _ in range(2):
            run = advance(c, run)
            checked(submit(c, run, "B"))
            run = checked(c.get(url))
        assert run["consecutiveWrong"] == 2
        help_step = advance(c, run)
        assert help_step["steps"][-1]["action"] in {"HINT", "REVIEW"}
        waiting = advance(c, help_step)
        assert waiting["pendingCard"]["kind"] == "OPEN"
        result = checked(submit(c, waiting, "我的理解"))
        assert result["result"] == "ungraded"
        after = checked(c.get(url))
        assert after["consecutiveWrong"] == 2
        review = advance(c, after)
        assert review["steps"][-1]["action"] == "REVIEW"
        assert "第 2 问" in review["steps"][-1]["text"]
        assert all("我的理解" not in str(prompt) for prompt in model.prompts)
        final = advance(c, review)
        checked(submit(c, final, "A"))
        assert checked(c.get(url))["consecutiveWrong"] == 0
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT COUNT(*) FROM answers").fetchone() == (4,)
            assert db.execute("SELECT COUNT(*) FROM review_rounds").fetchone() == (3,)


def test_target_snapshot_and_decline_new_mastered_run(tmp_path, model, monkeypatch):
    params = [0.8, 4]
    monkeypatch.setattr(routes, "parameters", lambda db: tuple(params))
    model.actions = ["QUIZ"] * 4
    with setup(tmp_path / "mastered.db") as (c, _clock, _learner, ids):
        run = checked(c.post(RUNS, json=ids))
        params[:] = [0.1, 1]
        url = f"{RUNS}/{run['runId']}"
        for _ in range(4):
            run = advance(c, run)
            assert run["maxSteps"] == 4 and run["target"] == 0.8
            checked(submit(c, run, "A"))
            run = checked(c.get(url))
        assert run["reason"] == "MASTERED" and run["mastery"] == 0.8
        assert checked(c.post(RUNS, json=ids), 409)["code"] == "POINT_MASTERED"


@pytest.mark.parametrize(
    "action,reason",
    [
        ("UNSUPPORTED", "INVALID_ACTION"),
        ("BAD_JSON", "INVALID_ACTION"),
        ("TIMEOUT", "MODEL_UNAVAILABLE"),
        ("QUIZ", "INVALID_CARD"),
        ("END", "MODEL_END"),
    ],
)
def test_illegal_decision_or_card_never_leaves_an_attempt(tmp_path, model, action, reason):
    model.actions = [action]
    model.invalid_card = True
    path = tmp_path / "failure.db"
    with setup(path) as (c, _clock, _learner, ids):
        run = advance(c, checked(c.post(RUNS, json=ids)))
        assert run["reason"] == reason
        assert run["status"] == ("COMPLETED" if action == "END" else "FAILED")
        assert run["stepCount"] == (1 if action == "END" else 0)
        assert checked(c.get(f"{API}/attempts", params=ids)) == {"items": []}
        assert advance(c, run) == run


def test_rate_limited_requests_still_allow_submission_and_recovery(tmp_path, model):
    model.actions = ["QUIZ", "HINT"]
    path = tmp_path / "window.db"
    with setup(path) as (c, clock, learner, ids):
        run = checked(c.post(RUNS, json=ids))
        with sqlite3.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            for _ in range(8):
                shared.consume(db, learner, clock.now, "TUTOR")
        waiting = advance(c, run)
        assert advance(c, run) == waiting
        checked(submit(c, waiting, "B"))
        url = f"{RUNS}/{run['runId']}"
        restored = checked(c.get(url))
        assert restored["consecutiveWrong"] == 1
        assert checked(c.post(url + "/step", json={"expectedStep": 1}), 429)["code"] == "RATE_LIMITED"
        clock.now += 60_000
        assert advance(c, restored)["stepCount"] == 2


def test_restart_after_save_failed_callback_only_observes_once(tmp_path, model):
    def broken_callback(db, event):
        raise RuntimeError("合成会话同步错误")

    model.actions = ["QUIZ"]
    path = tmp_path / "recover.db"
    with setup(path, observe=broken_callback) as (c, clock, _learner, ids):
        run = advance(c, checked(c.post(RUNS, json=ids)))
        checked(submit(c, run, "B"))
        cookies = dict(c.cookies)
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT status FROM coach_runs").fetchone() == ("WAITING_ANSWER",)
            assert db.execute("SELECT COUNT(*) FROM answers").fetchone() == (1,)
    with TestClient(create_app(path, clock=clock)) as fresh:
        fresh.cookies.update(cookies)
        url = f"{RUNS}/{run['runId']}"
        restored = checked(fresh.get(url))
        assert restored["status"] == "RUNNING" and restored["consecutiveWrong"] == 1
        assert checked(fresh.get(url)) == restored
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT delivered_at FROM coach_outbox").fetchone()[0] == clock.now
        checked(submit(fresh, run, "B"))
        assert checked(fresh.get(url)) == restored
        with sqlite3.connect(path) as db:
            for table in ("answers", "review_rounds", "coach_steps"):
                assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (1,)
            assert db.execute("SELECT delivered_at FROM coach_outbox").fetchone()[0] is not None


def test_same_run_concurrency_and_stopping_during_generation(tmp_path, model, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    model.actions = ["QUIZ"]
    started, release = Event(), Event()
    original = model.complete

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(8)
        return original(*args, **kwargs)

    monkeypatch.setattr(model, "complete", delayed)
    with (
        setup(tmp_path / "concurrent.db") as (c, _clock, _learner, ids),
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        requests = [pool.submit(c.post, RUNS, json=ids) for _ in range(8)]
        runs = [checked(f.result(timeout=8)) for f in requests]
        assert all(r == runs[0] for r in runs)
        run = runs[0]
        in_flight = pool.submit(advance, c, run)
        try:
            assert started.wait(8)
            assert advance(c, run) == run
            stopped = checked(c.post(f"{RUNS}/{run['runId']}/stop"))
            assert stopped["status"] == "STOPPED" and stopped["reason"] == "USER_STOPPED"
        finally:
            release.set()
        assert in_flight.result(timeout=8) == stopped
        assert checked(c.get(f"{API}/attempts", params=ids)) == {"items": []}


def test_owner_isolation_and_deactivation(tmp_path, model):
    path = tmp_path / "owner.db"
    model.actions = ["QUIZ"]
    with setup(path) as (c, _clock, _learner, ids), TestClient(create_app(path, clock=_clock)) as other:
        run = advance(c, checked(c.post(RUNS, json=ids)))
        url = f"{RUNS}/{run['runId']}"
        checked(other.get(f"{API}/session"))
        for response in [
            other.post(RUNS, json=ids),
            other.get(url),
            other.get(RUNS, params=ids),
            other.post(url + "/step", json={"expectedStep": 1}),
            other.post(url + "/stop"),
        ]:
            assert response.status_code == 403 and "合成题" not in response.text
        assert checked(c.get(url)) == run
        target = f"{API}/paths/{ids['scopeId']}"
        saved = checked(c.get(target))
        module = saved["modules"][0]
        update = {key: saved[key] for key in ("revision", "topic", "goal", "libraryIds")}
        update["modules"] = [
            {
                "id": module["id"],
                "title": module["title"],
                "points": [{"id": ids["pointId"], "type": "概念", "name": "进程调度", "active": False}],
            }
        ]
        checked(c.put(target, json=update))
        ended = checked(c.get(url))
        assert ended["reason"] == "POINT_INACTIVE" and ended["status"] == "FAILED"
        assert "pendingCard" not in ended
        assert submit(c, run, "A").status_code == 409
        assert checked(c.post(RUNS, json=ids), 409)["code"] == "POINT_INACTIVE"


def test_revocation_during_external_call_discards_output_and_keeps_reason(tmp_path, model, monkeypatch):
    path = tmp_path / "access.db"
    model.actions = ["EXPLAIN"]
    complete = model.complete
    with setup(path) as (c, _clock, _learner, ids):
        run = checked(c.post(RUNS, json=ids))

        def revoke(*args, **kwargs):
            # 在决策发送和返回之间移交路径，以模拟已成功提交的外部权限撤销。
            with sqlite3.connect(path) as db:
                db.execute("INSERT INTO learners(id,created_at) VALUES('new-owner',?)", (TODAY,))
                db.execute("UPDATE paths SET owner_id='new-owner' WHERE id=?", (ids["scopeId"],))
            return complete(*args, **kwargs)

        monkeypatch.setattr(model, "complete", revoke)
        url = f"{RUNS}/{run['runId']}"
        response = c.post(url + "/step", json={"expectedStep": 0})
        assert response.status_code == 403 and "请思考" not in response.text
        assert c.get(url).status_code == 403
        with sqlite3.connect(path) as db:
            row = db.execute("SELECT status,reason,step_count,ticket FROM coach_runs").fetchone()
            assert row == ("FAILED", "ACCESS_DENIED", 0, None)


def test_original_task_restrictions_are_rechecked_before_display(tmp_path, model, monkeypatch):
    policy = {"assignmentId": "synthetic-task", "restricted": False}

    def scope(*args, **kwargs):
        return policy.copy()

    monkeypatch.setattr(shared, "authorize", scope)
    model.actions = ["EXPLAIN"]
    with setup(tmp_path / "restricted.db") as (c, _clock, _learner, ids):
        run = advance(c, checked(c.post(RUNS, json={**ids, "assignmentId": "synthetic-task"})))
        assert "请思考" in str(run)
        policy["restricted"] = True
        historical = checked(c.get(f"{RUNS}/{run['runId']}"))
        assert "请思考" not in str(historical) and "提示模式" in str(historical)
        assert advance(c, historical)["status"] == "COMPLETED"
        assert len(model.prompts) == 1


def test_report_stops_waiting_and_prevents_invalid_reissue(tmp_path, model):
    model.actions = ["QUIZ"]
    with setup(tmp_path / "reported.db") as (c, _clock, _learner, ids):
        run = advance(c, checked(c.post(RUNS, json=ids)))
        attempt = run["pendingCard"]["attemptId"]
        report = checked(
            c.post(f"{API}/feedback/report", json={"attemptId": attempt, "reason": "核对选项"}), 201
        )
        assert report["quarantined"] is True
        after = checked(c.get(f"{RUNS}/{run['runId']}"))
        assert after["status"] == "FAILED" and after["reason"] == "INVALID_CARD"
        assert submit(c, run, "A").status_code == 409
        assert c.post(f"{API}/attempts/{attempt}/retry").status_code == 409


def test_search_returns_authorized_excerpt_or_continues_explaining(tmp_path, model, monkeypatch):
    from server import retrieval
    from server.context import ApiError

    model.actions = ["SEARCH", "SEARCH"]
    with setup(tmp_path / "search.db") as (c, _clock, _learner, ids):
        path = f"{API}/paths/{ids['scopeId']}"
        lib = checked(c.post(f"{API}/libraries", json={"name": "讲义"}), 201)
        current = checked(c.get(path))
        mod = current["modules"][0]
        updated = {k: current[k] for k in ["revision", "topic", "goal"]}
        updated.update(
            libraryIds=[lib["id"]],
            modules=[
                {
                    "id": mod["id"],
                    "title": mod["title"],
                    "points": [
                        {"id": ids["pointId"], "name": "进程调度", "type": "概念", "active": True}
                    ],
                }
            ],
        )
        checked(c.put(path, json=updated))
        target = f"{API}/libraries/{lib['id']}/documents"
        doc = checked(
            c.post(target, files={"file": ("note.txt", "进程调度指选择可运行的任务。".encode())}), 201
        )
        run = advance(c, checked(c.post(RUNS, json=ids)))
        assert "选择可运行的任务" in run["steps"][0]["text"]
        checked(
            c.post(
                target,
                files={"file": ("note.txt", "进程调度的新讲义。".encode())},
                data={"documentId": doc["documentId"]},
            ),
            201,
        )
        url = f"{RUNS}/{run['runId']}"
        assert "历史版本" in checked(c.get(url))["steps"][0]["text"]
        checked(c.post(url + "/stop"))

        def outage(*args):
            raise ApiError(503, "RETRIEVAL_UNAVAILABLE", "检索暂不可用。")

        monkeypatch.setattr(retrieval, "search", outage)
        later = advance(c, checked(c.post(RUNS, json=ids)))
        assert later["steps"][0]["action"] == "EXPLAIN"
        assert "未引用资料" in later["steps"][0]["text"]


def test_write_failure_keeps_attempt_and_step_atomic_and_can_retry(tmp_path, model):
    model.actions = ["QUIZ", "QUIZ"]
    path = tmp_path / "retry.db"
    with setup(path) as (c, _clock, _learner, ids):
        run = checked(c.post(RUNS, json=ids))
        url = f"{RUNS}/{run['runId']}"
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TRIGGER fail BEFORE INSERT ON coach_steps BEGIN SELECT RAISE(ABORT,'rollback'); END"
            )
        r = c.post(url + "/step", json={"expectedStep": 0})
        assert r.status_code == 503
        with sqlite3.connect(path) as db:
            for table in ("coach_steps", "attempts", "card_versions"):
                assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
            assert db.execute("SELECT status,step_count,ticket FROM coach_runs").fetchone() == (
                "RUNNING",
                0,
                None,
            )
            db.execute("DROP TRIGGER fail")
        assert checked(c.get(url)) == run
        assert advance(c, run)["status"] == "WAITING_ANSWER"


def test_repeated_lectures_switch_to_actual_model_exercise(tmp_path, model):
    model.actions = ["EXPLAIN", "EXPLAIN"]
    with setup(tmp_path / "loop.db") as (c, _clock, _learner, ids):
        first = advance(c, checked(c.post(RUNS, json=ids)))
        assert first["steps"][0]["action"] == "EXPLAIN"
        follow_up = advance(c, first)
        assert follow_up["status"] == "WAITING_ANSWER" and follow_up["pendingCard"]["source"] == "COACH"
        assert model.cards == 1
