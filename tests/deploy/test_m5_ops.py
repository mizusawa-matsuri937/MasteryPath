"""M5 / DEV-014 离线运维、安全、故障与恢复核验测试。

不访问外网，不启动浏览器或外部模型，不读取本地凭据或个人数据库。
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from shutil import copyfile

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from deploy.availability import (
    ANNUAL_TARGET_PCT,
    BEIJING,
    PROBE_ANSWER,
    PROBE_STEM,
    init_probe_account,
    run_probe,
    run_window,
    summarize,
)
from deploy.backup import BackupError, daily, verify
from deploy.capacity import inspect_database, v33_table_4_2
from deploy.recovery import rehearse
from server.context import COOKIE_NAME
from server.db import Database
from server.identity.accounts import create as create_account
from server.identity.passwords import Registration
from server.identity.passwords import encode as encode_password
from server.main import create_app
from server.migrate import MIGRATION_DIRS, migrate
from server.review.schedule import apply as apply_schedule
from server.review.schedule import plan as plan_schedule

API = "/api/v1"


@pytest.fixture(autouse=True)
def offline_env(monkeypatch):
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.delenv("MP_EMBED_BASE_URL", raising=False)
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("MP_LLM_API_KEY", raising=False)


class MutableClock:
    def __init__(self, initial_ms: int = 1798628400000):
        self.now = initial_ms

    def __call__(self) -> int:
        return self.now


def _register_and_prepare_point(client: TestClient, username: str, password: str, topic: str) -> dict:
    assert client.get(f"{API}/session").status_code == 200
    reg = client.post(
        f"{API}/auth/register",
        json={"username": username, "password": password, "displayName": username},
    )
    assert reg.status_code == 201, reg.text
    path = client.post(f"{API}/paths", json={"topic": topic, "goal": "ops verification"}).json()
    saved = client.put(
        f"{API}/paths/{path['id']}",
        json={
            "topic": topic,
            "goal": "ops verification",
            "libraryIds": [],
            "revision": path["revision"],
            "modules": [{"title": "核心模块", "points": [{"name": "关键知识点", "type": "概念"}]}],
        },
    )
    assert saved.status_code == 200, saved.text
    point_id = saved.json()["modules"][0]["points"][0]["id"]
    return {
        "learnerId": reg.json()["learnerId"],
        "accountId": reg.json()["account"]["id"],
        "scopeId": path["id"],
        "pointId": point_id,
    }


def _issue_self_card(client: TestClient, scope_id: str, point_id: str, answer: str = "FCFS") -> dict:
    resp = client.post(
        f"{API}/paths/{scope_id}/cards",
        json={
            "pointId": point_id,
            "kind": "SHORT",
            "stem": "调度策略简称",
            "correctAnswer": answer,
            "explanation": "先来先服务",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 1. 容量核对（V3.3 表 4-2 十进制单位）与合成库实测
# ---------------------------------------------------------------------------


def test_capacity_v33_table_4_2_decimal_exact():
    report = v33_table_4_2()
    assert "1,000,000 KB" in report["unitSystem"]

    pilot = report["scenarios"]["pilot"]
    assert pilot["assumptions"]["users"] == 500
    assert pilot["assumptions"]["courses"] == 10
    assert pilot["assumptions"]["documents"] == 1200
    assert pilot["categories"]["accountsAndProgress"]["gb"] == 0.10
    assert pilot["categories"]["originals"]["gb"] == 3.00
    assert pilot["categories"]["chunksAndIndex"]["gb"] == 0.60
    assert pilot["categories"]["dialogueAndPractice"]["gb"] == 0.90
    assert pilot["categories"]["mistakesAndImages"]["gb"] == 8.20
    assert pilot["categories"]["reportsAndAudit"]["gb"] == 0.70
    assert pilot["businessSubtotalGb"] == 13.50
    assert pilot["overheadGb"] == 4.05
    assert pilot["onlineTotalGb"] == 17.55
    assert pilot["sensitivity"]["mistakeImageAvg800KbExtraGb"] == 8.00
    assert pilot["dailyFullBackup7DayReference"]["excludedFromOnlineTotal"] is True
    assert pilot["dailyFullBackup7DayReference"]["businessBaselineGb"] == 94.50
    assert pilot["dailyFullBackup7DayReference"]["onlineUpperBoundGb"] == 122.85

    three_year = report["scenarios"]["threeYear"]
    assert three_year["assumptions"]["users"] == 3000
    assert three_year["assumptions"]["courses"] == 60
    assert three_year["assumptions"]["documents"] == 20400
    assert three_year["categories"]["accountsAndProgress"]["gb"] == 1.80
    assert three_year["categories"]["originals"]["gb"] == 48.00
    assert three_year["categories"]["chunksAndIndex"]["gb"] == 10.20
    assert three_year["categories"]["dialogueAndPractice"]["gb"] == 16.20
    assert three_year["categories"]["mistakesAndImages"]["gb"] == 147.60
    assert three_year["categories"]["reportsAndAudit"]["gb"] == 12.60
    assert three_year["businessSubtotalGb"] == 236.40
    assert three_year["overheadGb"] == 70.92
    assert three_year["onlineTotalGb"] == 307.32
    assert three_year["sensitivity"]["mistakeImageAvg800KbExtraGb"] == 144.00
    assert three_year["dailyFullBackup7DayReference"]["excludedFromOnlineTotal"] is True


def test_capacity_inspect_synthetic_database_and_redaction(tmp_path):
    db_path = tmp_path / "synthetic-capacity.sqlite3"
    database = Database(db_path)
    applied = migrate(database)
    assert len(applied) == 11

    original_blob = b"A" * 24_000
    out = BytesIO()
    Image.new("RGB", (32, 32), "blue").save(out, format="PNG")
    image_blob = out.getvalue()

    with database.transaction(write=True) as db:
        db.execute("INSERT INTO learners VALUES('u1', 1000)")
        db.execute(
            """INSERT INTO accounts(id,learner_id,username,display_name,password_digest,is_admin,qualification,created_at)
               VALUES('acc1','u1','cap_user','容量用户','scrypt-v1$00$00',0,'APPROVED',1000)"""
        )
        db.execute("INSERT INTO scopes VALUES('c1', 'COURSE')")
        db.execute(
            "INSERT INTO courses(id,name,term,teacher_id,created_at) VALUES('c1','课程甲','2026秋','u1',1000)"
        )
        db.execute("INSERT INTO course_members VALUES('c1','u1','TEACHER',1000)")
        db.execute("INSERT INTO modules VALUES('m1','c1','第一章',1)")
        db.execute("INSERT INTO points VALUES('pt1','c1','m1','知识点一','概念',1,1)")
        db.execute("INSERT INTO libraries VALUES('lib1','u1','资料库',1000)")
        db.execute(
            "INSERT INTO documents(id,library_id,name,active_version_id,created_at) VALUES('d1','lib1','doc.txt','v1',1000)"
        )
        db.execute(
            """INSERT INTO document_versions(id,document_id,version_number,name,media_type,created_at,status,allow_ocr)
               VALUES('v1','d1',1,'doc.txt','text/plain',1000,'READY',0)"""
        )
        db.execute("INSERT INTO version_originals VALUES('v1', ?)", (original_blob,))
        db.execute(
            """INSERT INTO chunks(id,version_id,ordinal,text,paragraph,end_paragraph,search_id,terms,live)
               VALUES('ch1','v1',1,'sample chunk payload text',1,1,1,'sample chunk payload',1)"""
        )
        db.execute(
            "INSERT INTO mistake_images VALUES('img1','u1','c1','image/png',?,1000)",
            (image_blob,),
        )
        db.execute(
            """INSERT INTO mistakes(id,learner_id,scope_id,point_id,stem,answer,cause,source,image_id,confirmed_at,updated_at)
               VALUES('mk1','u1','c1','pt1','题干内容','答案内容','概念不清','PHOTO','img1',1000,1000)"""
        )

    measured = inspect_database(db_path)
    assert measured["databaseFile"] == "synthetic-capacity.sqlite3"
    assert measured["migrationsCount"] == 11
    assert measured["storageBytes"]["mainBytes"] > 0
    assert measured["storageBytes"]["totalDiskBytes"] >= measured["storageBytes"]["mainBytes"]
    assert measured["tables"]["version_originals"]["rows"] == 1
    assert measured["tables"]["chunks"]["rows"] == 1
    assert measured["tables"]["mistake_images"]["rows"] == 1
    assert measured["blobAverages"]["originalDocument"]["avgBytes"] == len(original_blob)
    assert measured["blobAverages"]["originalDocument"]["avgDecimalKb"] == 24.0
    assert measured["blobAverages"]["mistakeImage"]["avgBytes"] == len(image_blob)

    serialized = json.dumps(measured, ensure_ascii=False)
    assert str(tmp_path) not in serialized
    assert "cap_user" not in serialized
    assert "题干内容" not in serialized


# ---------------------------------------------------------------------------
# 2. 每分钟隔离可用性探针（deploy.availability）
# ---------------------------------------------------------------------------


def test_availability_probe_isolated_and_non_interfering(tmp_path):
    db_path = tmp_path / "availability.sqlite3"
    clock = MutableClock()
    app = create_app(db_path, clock=clock)
    probe_password = "Probe-Only-Password-2026"
    ledger = tmp_path / "probe.jsonl"

    with TestClient(app) as student_client, TestClient(app) as probe_client:
        student = _register_and_prepare_point(
            student_client, "real_student_01", "StudentPass-2026!", "真实学生路径"
        )
        student_card = _issue_self_card(student_client, student["scopeId"], student["pointId"])
        first_submit = student_client.post(
            f"{API}/attempts/submit",
            json={"attemptId": student_card["attemptId"], "answer": "FCFS"},
        )
        assert first_submit.status_code == 200
        before_path = student_client.get(f"{API}/paths/{student['scopeId']}").json()
        before_attempts = student_client.get(
            f"{API}/attempts",
            params={"scopeId": student["scopeId"], "pointId": student["pointId"]},
        ).json()

        target = init_probe_account(
            probe_client,
            username="mp_probe_isolated",
            password=probe_password,
            timeout_seconds=5.0,
        )
        assert target.username == "mp_probe_isolated"
        assert target.scope_id != student["scopeId"]

        fixed_now = datetime(2026, 12, 28, 10, 15, 12, tzinfo=BEIJING)
        record, _ = run_probe(
            probe_client,
            username="mp_probe_isolated",
            password=probe_password,
            target=target,
            timeout_seconds=5.0,
            ledger=ledger,
            now_fn=lambda: fixed_now,
        )
        assert record["status"] == "OK"
        assert record["httpStatus"] == 200
        assert record["stage"] == "verify_result"
        assert record["minuteSlot"] == "2026-12-28T10:15+08:00"
        assert record["errorCode"] is None

        # 真实学生的数据、进度和作答数丝毫不受隔离探针影响。
        assert student_client.get(f"{API}/paths/{student['scopeId']}").json() == before_path
        assert (
            student_client.get(
                f"{API}/attempts",
                params={"scopeId": student["scopeId"], "pointId": student["pointId"]},
            ).json()
            == before_attempts
        )

    # 模拟 systemd oneshot 每次无 Cookie 独立进程执行探针，不得累积孤儿 learners 行。
    with sqlite3.connect(db_path) as conn:
        learners_before = conn.execute("SELECT COUNT(*) FROM learners").fetchone()[0]
    with TestClient(app) as fresh_probe:
        rec2, _ = run_probe(
            fresh_probe,
            username="mp_probe_isolated",
            password=probe_password,
            target=target,
            timeout_seconds=5.0,
            ledger=ledger,
            now_fn=lambda: fixed_now + timedelta(minutes=1),
        )
        assert rec2["status"] == "OK"
    with sqlite3.connect(db_path) as conn:
        learners_after = conn.execute("SELECT COUNT(*) FROM learners").fetchone()[0]
    assert learners_after == learners_before

    assert ledger.stat().st_mode & 0o077 == 0
    raw_ledger = ledger.read_text(encoding="utf-8")
    assert probe_password not in raw_ledger
    assert COOKIE_NAME not in raw_ledger
    assert PROBE_STEM not in raw_ledger
    assert PROBE_ANSWER not in raw_ledger


def test_availability_timeout_missed_minutes_and_annual_guard(tmp_path):
    db_path = tmp_path / "availability-timeout.sqlite3"
    clock = MutableClock()
    app = create_app(db_path, clock=clock)
    probe_password = "Probe-Timeout-Pass-2026"
    ledger = tmp_path / "window.jsonl"

    with TestClient(app) as client:
        target = init_probe_account(
            client,
            username="mp_probe_timeout",
            password=probe_password,
            timeout_seconds=5.0,
        )

        # 1) 模拟耗时超过 5 秒预算 -> 即使请求全部 200 仍必须判为 TIMEOUT。
        ticks = iter([100.0, 100.1, 100.2, 100.3, 100.4, 105.6, 105.7, 105.8, 105.9])

        def slow_monotonic() -> float:
            return next(ticks, 106.0)

        timeout_record, _ = run_probe(
            client,
            username="mp_probe_timeout",
            password=probe_password,
            target=target,
            timeout_seconds=5.0,
            ledger=ledger,
            now_fn=lambda: datetime(2026, 12, 28, 10, 3, 5, tzinfo=BEIJING),
            monotonic_fn=slow_monotonic,
        )
        assert timeout_record["status"] == "TIMEOUT"
        assert timeout_record["errorCode"] == "TIMEOUT"

        # 2) 模拟底层 httpx.TimeoutException -> 记 TIMEOUT 且 httpStatus 为 None。
        class TimeoutClient:
            def request(self, *args, **kwargs):
                raise httpx.ReadTimeout("simulated timeout")

        net_timeout, _ = run_probe(
            TimeoutClient(),  # type: ignore[arg-type]
            username="mp_probe_timeout",
            password=probe_password,
            target=target,
            timeout_seconds=5.0,
            now_fn=lambda: datetime(2026, 12, 28, 10, 4, 5, tzinfo=BEIJING),
        )
        assert net_timeout["status"] == "TIMEOUT"
        assert net_timeout["httpStatus"] is None
        assert net_timeout["errorCode"] == "TIMEOUT"

        # 3) 在 10 分钟窗口 [10:00 .. 10:09] 中补充 7 个正常槽（其中 10:02 额外混入 1 条 ERROR），
        #    10:03 已为 TIMEOUT，10:05 与 10:08 故意缺失（漏测）。
        for minute in (0, 1, 2, 4, 6, 7, 9):
            rec, _ = run_probe(
                client,
                username="mp_probe_timeout",
                password=probe_password,
                target=target,
                timeout_seconds=5.0,
                ledger=ledger,
                now_fn=lambda m=minute: datetime(2026, 12, 28, 10, m, 5, tzinfo=BEIJING),
            )
            assert rec["status"] == "OK"

    # 在 10:02 槽再写入一条 ERROR，验证同槽只要存在失败则不计成功。
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "minuteSlot": "2026-12-28T10:02+08:00",
                    "checkedAt": "2026-12-28T10:02:30+08:00",
                    "status": "ERROR",
                    "latencyMs": 30.0,
                    "httpStatus": 503,
                    "stage": "submit_answer",
                    "timeoutSeconds": 5.0,
                    "errorCode": "HTTP_503",
                }
            )
            + "\n"
        )

    summary = summarize(
        ledger,
        start="2026-12-28T10:00+08:00",
        end="2026-12-28T10:09+08:00",
    )
    assert summary["observedMinutes"] == 10
    assert summary["missedMinutes"] == 2
    assert summary["timeoutMinutes"] == 1
    assert summary["errorMinutes"] == 1
    assert summary["succeededMinutes"] == 6
    assert summary["failedMinutes"] == 4
    assert summary["observedAvailabilityPct"] == 60.0
    assert summary["annualTargetPct"] == ANNUAL_TARGET_PCT
    assert summary["certifiesAnnualTarget"] is False
    assert "短期" in summary["scopeNotice"] and "99.0%" in summary["scopeNotice"]

    # 4) 验证连续窗口全部成功（100%）时，certifiesAnnualTarget 依然恒为 False。
    clean_ledger = tmp_path / "clean-window.jsonl"
    base = datetime(2026, 12, 28, 11, 0, 5, tzinfo=BEIJING)
    step = {"i": 0}

    def step_now() -> datetime:
        current = base + timedelta(minutes=step["i"])
        step["i"] += 1
        return current

    with TestClient(app) as client:
        run_res = run_window(
            client,
            username="mp_probe_timeout",
            password=probe_password,
            ledger=clean_ledger,
            minutes=3,
            interval_seconds=0.0,
            timeout_seconds=5.0,
            now_fn=step_now,
        )
    assert run_res["completedRounds"] == 3
    assert run_res["summary"]["observedMinutes"] == 3
    assert run_res["summary"]["succeededMinutes"] == 3
    assert run_res["summary"]["failedMinutes"] == 0
    assert run_res["summary"]["observedAvailabilityPct"] == 100.0
    assert run_res["summary"]["annualTargetPct"] == 99.0
    assert run_res["summary"]["certifiesAnnualTarget"] is False


def test_availability_run_window_deducts_probe_elapsed_from_sleep(tmp_path):
    db_path = tmp_path / "availability-drift.sqlite3"
    app = create_app(db_path, clock=MutableClock())
    probe_password = "Probe-Drift-Pass-2026!"
    ledger = tmp_path / "drift.jsonl"

    mono = {"now": 1000.0}
    round_durations = iter([1.5, 2.25, 0.5])
    sleeps: list[float] = []
    wall_base = datetime(2026, 12, 28, 12, 0, 5, tzinfo=BEIJING)
    slot_idx = {"i": 0}

    def fake_monotonic() -> float:
        return mono["now"]

    def fake_now() -> datetime:
        current = wall_base + timedelta(minutes=slot_idx["i"])
        slot_idx["i"] += 1
        return current

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        mono["now"] += seconds

    class TimedClientProxy:
        def __init__(self, inner: TestClient):
            self._inner = inner

        def request(self, method: str, path: str, **kwargs):
            kwargs.pop("timeout", None)
            resp = self._inner.request(method, path, **kwargs)
            if path == f"{API}/attempts/submit":
                mono["now"] += next(round_durations)
            return resp

    with TestClient(app) as raw_client:
        init_probe_account(
            raw_client,
            username="mp_probe_drift",
            password=probe_password,
            timeout_seconds=5.0,
        )
        result = run_window(
            TimedClientProxy(raw_client),  # type: ignore[arg-type]
            username="mp_probe_drift",
            password=probe_password,
            ledger=ledger,
            minutes=3,
            interval_seconds=60.0,
            timeout_seconds=5.0,
            now_fn=fake_now,
            monotonic_fn=fake_monotonic,
            sleeper=fake_sleep,
        )

    assert result["completedRounds"] == 3
    assert sleeps == pytest.approx([58.5, 57.75])

    # 若单轮耗时已达到或超过设定间隔，则不再额外休眠。
    overrun_sleeps: list[float] = []
    overrun_durations = iter([2.0, 0.2])

    class OverrunProxy:
        def __init__(self, inner: TestClient):
            self._inner = inner

        def request(self, method: str, path: str, **kwargs):
            kwargs.pop("timeout", None)
            resp = self._inner.request(method, path, **kwargs)
            if path == f"{API}/attempts/submit":
                mono["now"] += next(overrun_durations)
            return resp

    with TestClient(app) as raw_client:
        run_window(
            OverrunProxy(raw_client),  # type: ignore[arg-type]
            username="mp_probe_drift",
            password=probe_password,
            ledger=tmp_path / "overrun.jsonl",
            minutes=2,
            interval_seconds=1.5,
            timeout_seconds=5.0,
            now_fn=fake_now,
            monotonic_fn=fake_monotonic,
            sleeper=overrun_sleeps.append,
        )
    assert overrun_sleeps == []


# ---------------------------------------------------------------------------
# 3. 独立故障核验：并发同标识重发去重 + review_rounds 写入失败全事务回滚
# ---------------------------------------------------------------------------


def test_concurrent_same_attempt_dedup_and_different_answer_conflict(tmp_path):
    db_path = tmp_path / "concurrent-dedup.sqlite3"
    clock = MutableClock()
    app = create_app(db_path, clock=clock)

    with TestClient(app) as setup_client:
        info = _register_and_prepare_point(
            setup_client, "dedup_user", "DedupPass-2026!", "并发重发验证"
        )
        card = _issue_self_card(setup_client, info["scopeId"], info["pointId"], answer="FCFS")
        session_cookie = setup_client.cookies.get(COOKIE_NAME)
        assert session_cookie

    def send_once(_: int) -> tuple[int, dict]:
        with TestClient(create_app(db_path, clock=clock)) as worker:
            worker.cookies.set(COOKIE_NAME, session_cookie)
            resp = worker.post(
                f"{API}/attempts/submit",
                json={"attemptId": card["attemptId"], "answer": "FCFS"},
            )
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(send_once, range(6)))

    assert all(status == 200 for status, _ in results)
    payloads = [body for _, body in results]
    assert all(body == payloads[0] for body in payloads)
    assert payloads[0]["result"] == "correct"
    assert payloads[0]["mastery"] == 0.2

    with Database(db_path).transaction() as db:
        assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 1
        assert (
            db.execute("SELECT count(*) FROM review_rounds WHERE status='SCHEDULED'").fetchone()[0]
            == 1
        )
        assert db.execute("SELECT mastery FROM progress").fetchone()[0] == 20

    # 同一 attemptId 提交不同答案必须返回 409 拒绝覆盖，原记录不变。
    with TestClient(app) as verify_client:
        verify_client.cookies.set(COOKIE_NAME, session_cookie)
        conflict = verify_client.post(
            f"{API}/attempts/submit",
            json={"attemptId": card["attemptId"], "answer": "SJF"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "ATTEMPT_CONFLICT"

    with Database(db_path).transaction() as db:
        row = db.execute("SELECT answer, mastery FROM answers WHERE attempt_id=?", (card["attemptId"],)).fetchone()
        assert row["answer"] == "FCFS" and row["mastery"] == 20


def test_review_rounds_write_failure_rolls_back_answers_progress_and_rounds(tmp_path):
    db_path = tmp_path / "rollback.sqlite3"
    clock = MutableClock()
    app = create_app(db_path, clock=clock)

    with TestClient(app) as client:
        info = _register_and_prepare_point(
            client, "rollback_user", "RollbackPass-2026!", "回滚验证"
        )
        first_card = _issue_self_card(client, info["scopeId"], info["pointId"], answer="FCFS")
        first_resp = client.post(
            f"{API}/attempts/submit",
            json={"attemptId": first_card["attemptId"], "answer": "FCFS"},
        )
        assert first_resp.status_code == 200 and first_resp.json()["mastery"] == 0.2

        second_card = _issue_self_card(client, info["scopeId"], info["pointId"], answer="FCFS")

        # 记录故障注入前核心三表状态。
        database = Database(db_path)
        with database.transaction() as db:
            before_answers = db.execute("SELECT * FROM answers ORDER BY sequence").fetchall()
            before_progress = db.execute("SELECT * FROM progress").fetchall()
            before_rounds = db.execute("SELECT * FROM review_rounds ORDER BY id").fetchall()

        # 注入 review_rounds 写入失败触发器。
        with database.transaction(write=True) as db:
            db.execute(
                """CREATE TRIGGER inject_review_round_failure
                   BEFORE INSERT ON review_rounds
                   BEGIN
                       SELECT RAISE(ABORT, 'injected_review_round_failure');
                   END"""
            )

        clock.now += 60_000
        failed = client.post(
            f"{API}/attempts/submit",
            json={"attemptId": second_card["attemptId"], "answer": "FCFS"},
        )
        assert failed.status_code == 503
        assert failed.json()["code"] == "STORAGE_UNAVAILABLE"

        # 确认 answers、progress、review_rounds 全部完整回滚保持原值。
        with database.transaction() as db:
            assert [tuple(r) for r in db.execute("SELECT * FROM answers ORDER BY sequence")] == [
                tuple(r) for r in before_answers
            ]
            assert [tuple(r) for r in db.execute("SELECT * FROM progress")] == [
                tuple(r) for r in before_progress
            ]
            assert [tuple(r) for r in db.execute("SELECT * FROM review_rounds ORDER BY id")] == [
                tuple(r) for r in before_rounds
            ]

        # 清除故障后重交同一作答标识可正常提交。
        with database.transaction(write=True) as db:
            db.execute("DROP TRIGGER inject_review_round_failure")

        recovered = client.post(
            f"{API}/attempts/submit",
            json={"attemptId": second_card["attemptId"], "answer": "FCFS"},
        )
        assert recovered.status_code == 200
        assert recovered.json()["mastery"] == 0.4


# ---------------------------------------------------------------------------
# 4. 安全、权限与审计校验
# ---------------------------------------------------------------------------


def test_security_password_hash_sqli_rbac_disable_and_audit(tmp_path):
    db_path = tmp_path / "security.sqlite3"
    clock = MutableClock()
    database = Database(db_path)
    migrate(database)
    admin_password = "AdminSecure-Password-2026!"
    with database.transaction(write=True) as db:
        create_account(
            db,
            Registration(username="sec_admin", displayName="安全管理员", password=admin_password),
            encode_password(admin_password),
            clock.now,
            admin=True,
        )

    app = create_app(db_path, clock=clock)
    shared_secret = "SameUserPass-2026!"

    with TestClient(app) as user_a, TestClient(app) as user_b, TestClient(app) as admin_client:
        info_a = _register_and_prepare_point(user_a, "sec_user_a", shared_secret, "安全校验路径A")
        _register_and_prepare_point(user_b, "sec_user_b", shared_secret, "安全校验路径B")

        # 1) 加盐单向散列：无明文、scrypt-v1 前缀、相同密码不同随机盐。
        with database.transaction() as db:
            digests = dict(
                db.execute(
                    "SELECT username, password_digest FROM accounts WHERE username IN ('sec_user_a','sec_user_b')"
                ).fetchall()
            )
        for digest in digests.values():
            assert digest.startswith("scrypt-v1$")
            assert shared_secret not in digest
        assert digests["sec_user_a"] != digests["sec_user_b"]

        # 2) 非管理员访问与修改系统参数被拒绝（403）。
        assert user_a.get(f"{API}/admin/settings").status_code == 403
        denied_put = user_a.put(
            f"{API}/admin/settings",
            json={
                "revision": 1,
                "reason": "越权修改测试",
                "values": {
                    "loginAttempts": 5,
                    "lockMinutes": 15,
                    "coachSteps": 12,
                    "masteryThreshold": 0.5,
                    "model": None,
                    "chunkSize": 800,
                    "chunkOverlap": 80,
                },
            },
        )
        assert denied_put.status_code == 403

        # 3) 管理员登录与参数化查询拦截 SQL 注入样例。
        assert admin_client.get(f"{API}/session").status_code == 200
        assert (
            admin_client.post(
                f"{API}/auth/login",
                json={"username": "sec_admin", "password": admin_password},
            ).status_code
            == 200
        )

        # 登录注入
        sqli_login = user_b.post(
            f"{API}/auth/login",
            json={"username": "' OR '1'='1", "password": "any-password"},
        )
        assert sqli_login.status_code in (401, 422)

        # 账号搜索注入：只作字面子串匹配，不返回任何账号，更不破坏表。
        sqli_search = admin_client.get(
            f"{API}/admin/accounts", params={"q": "' OR 1=1 --"}
        )
        assert sqli_search.status_code == 200
        assert sqli_search.json()["items"] == []

        # 路径检索注入：安全执行且 accounts 表完好。
        sqli_rag = user_a.post(
            f"{API}/paths/{info_a['scopeId']}/search",
            json={"query": "scheduler'); DROP TABLE accounts; --"},
        )
        assert sqli_rag.status_code == 200
        with database.transaction() as db:
            assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 3

        # 邀请码预览注入
        sqli_invite = user_a.post(
            f"{API}/courses/preview", json={"code": "1' OR '1'='1"}
        )
        assert sqli_invite.status_code == 422

        # 4) 禁用账号后旧会话立即失效，且不可重新登录。
        assert user_a.post(f"{API}/paths", json={"topic": "禁用前可创建"}).status_code == 201
        clock.now += 10_000
        disable_resp = admin_client.post(
            f"{API}/admin/accounts/{info_a['accountId']}/status",
            json={"disabled": True, "reason": "M5 安全核验禁用测试"},
        )
        assert disable_resp.status_code == 200
        assert disable_resp.json()["disabled"] is True

        assert user_a.get(f"{API}/auth/me").status_code in (401, 403)
        assert user_a.post(f"{API}/paths", json={"topic": "禁用后应失败"}).status_code in (401, 403)
        relogin = user_a.post(
            f"{API}/auth/login",
            json={"username": "sec_user_a", "password": shared_secret},
        )
        assert relogin.status_code == 403
        assert relogin.json()["code"] == "ACCOUNT_DISABLED"

        # 5) 管理员修改配置并核验审计日志按时间窗口与动作代码可查且无敏感信息。
        current_settings = admin_client.get(f"{API}/admin/settings").json()
        new_values = dict(current_settings["values"])
        new_values["masteryThreshold"] = 0.85
        clock.now += 10_000
        updated = admin_client.put(
            f"{API}/admin/settings",
            json={
                "revision": current_settings["revision"],
                "reason": "M5 核验审计留痕",
                "values": new_values,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["values"]["masteryThreshold"] == 0.85

        audit_status = admin_client.get(
            f"{API}/admin/audit",
            params={
                "start": "2026-12-30T18:59:00+08:00",
                "end": "2026-12-30T19:05:00+08:00",
                "action": "ACCOUNT_STATUS",
            },
        )
        assert audit_status.status_code == 200
        status_items = audit_status.json()["items"]
        assert len(status_items) == 1
        assert status_items[0]["actorName"] == "安全管理员"
        assert status_items[0]["target"] == info_a["accountId"]
        assert status_items[0]["before"] == {"disabled": False}
        assert status_items[0]["after"] == {"disabled": True}

        audit_settings = admin_client.get(
            f"{API}/admin/audit",
            params={
                "start": "2026-12-30T18:59:00+08:00",
                "end": "2026-12-30T19:05:00+08:00",
                "action": "SETTINGS_CHANGED",
            },
        )
        assert audit_settings.status_code == 200
        settings_items = audit_settings.json()["items"]
        assert len(settings_items) == 1
        assert settings_items[0]["before"]["masteryThreshold"] == 0.8
        assert settings_items[0]["after"]["masteryThreshold"] == 0.85
        raw_audit = json.dumps(status_items + settings_items, ensure_ascii=False)
        assert admin_password not in raw_audit
        assert shared_secret not in raw_audit


# ---------------------------------------------------------------------------
# 5. 迭代一（001～005）与迭代二（001～011）备份、校验、新路径恢复与 FTS5 重建
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("iteration", [1, 2])
def test_iteration_backup_verify_restore_and_fts5_excludes_archived(tmp_path, iteration):
    now = 1798628400000
    iter1_dir = tmp_path / "iter1_migrations"
    iter1_dir.mkdir()
    for directory in MIGRATION_DIRS:
        for sql in directory.glob("*.sql"):
            if int(sql.name[:3]) <= 5:
                copyfile(sql, iter1_dir / sql.name)

    source_path = tmp_path / f"source-iter{iteration}.sqlite3"
    source_db = Database(source_path)
    applied_1 = migrate(source_db, (iter1_dir,))
    assert len(applied_1) == 5

    with source_db.transaction(write=True) as db:
        db.execute("INSERT INTO learners VALUES('owner', ?)", (now,))
        db.execute("INSERT INTO scopes VALUES('p1', 'PATH')")
        db.execute(
            "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('p1','owner','备份路径','',1,?)",
            (now,),
        )
        db.execute("INSERT INTO modules VALUES('m1','p1','模块1',1)")
        db.execute("INSERT INTO points VALUES('pt1','p1','m1','知识点1','概念',1,1)")
        db.execute(
            """INSERT INTO card_versions(id,scope_id,point_id,kind,stem,options,correct_answer,origin,created_at,created_by)
               VALUES('cv1','p1','pt1','SHORT','题干','[]','FCFS','SELF',?,'owner')""",
            (now,),
        )
        db.execute(
            """INSERT INTO attempts(id,learner_id,scope_id,point_id,card_version,source,issued_at)
               VALUES('att1','owner','p1','pt1','cv1','SELF',?)""",
            (now,),
        )
        next_plan = plan_schedule(None, "incorrect", now, 0.8)
        db.execute(
            """INSERT INTO answers(attempt_id,answer,result,mastery,threshold,factor,consecutive_success,interval_days,due_at,saved_at)
               VALUES('att1','wrong','incorrect',0,0.8,218,0,0,?,?)""",
            (next_plan.due_at, now),
        )
        apply_schedule(db, db.execute("SELECT * FROM attempts WHERE id='att1'").fetchone(), next_plan, now)

        db.execute("INSERT INTO libraries VALUES('lib1','owner','私有库',?)", (now,))
        db.execute("INSERT INTO scope_libraries VALUES('p1','lib1',1)")
        db.execute(
            "INSERT INTO documents(id,library_id,name,active_version_id,created_at) VALUES('doc1','lib1','notes.txt','v_active',?)",
            (now,),
        )
        for ver_num, ver_id, term in (
            (1, "v_archived", "deprecatedalpha"),
            (2, "v_active", "activebeta"),
        ):
            db.execute(
                """INSERT INTO document_versions(id,document_id,version_number,name,media_type,created_at,status,allow_ocr)
                   VALUES(?,'doc1',?,'notes.txt','text/plain',?,'PROCESSING',0)""",
                (ver_id, ver_num, now),
            )
            db.execute("INSERT INTO version_originals VALUES(?, ?)", (ver_id, term.encode("utf-8")))
            db.execute(
                """INSERT INTO chunks(id,version_id,ordinal,text,paragraph,end_paragraph,search_id,terms)
                   VALUES(?,?,1,?,1,1,?,?)""",
                (f"ch_{ver_id}", ver_id, term, ver_num, term),
            )
            db.execute("UPDATE document_versions SET status='READY' WHERE id=?", (ver_id,))
            if ver_id == "v_archived":
                db.execute("UPDATE document_versions SET status='ARCHIVED' WHERE id=?", (ver_id,))

        db.execute(
            """INSERT INTO tutor_questions(id,learner_id,scope_id,point_id,topic,question,created_at,version)
               VALUES('q1','owner','p1','pt1','主题','问题',?,1)""",
            (now,),
        )
        db.execute(
            "INSERT INTO tutor_answers(id,question_id,text,generated_at,model) VALUES('a1','q1','回答',?,'test')",
            (now,),
        )
        db.execute(
            """INSERT INTO tutor_citations(id,answer_id,number,library_id,library_name,document_id,version_id,chunk_id,paragraph)
               VALUES('cit1','a1',1,'lib1','私有库','doc1','v_archived','ch_v_archived',1)"""
        )

    if iteration == 2:
        migrate(source_db)
        out = BytesIO()
        Image.new("RGB", (20, 20), "white").save(out, format="PNG")
        img_bytes = out.getvalue()
        with source_db.transaction(write=True) as db:
            db.execute(
                """INSERT INTO accounts(id,learner_id,username,display_name,password_digest,is_admin,qualification,created_at)
                   VALUES('acc1','owner','iter2_teacher','教师','scrypt-v1$00$00',0,'APPROVED',?)""",
                (now,),
            )
            db.execute("INSERT INTO scopes VALUES('c1','COURSE')")
            db.execute(
                "INSERT INTO courses(id,name,term,teacher_id,created_at) VALUES('c1','操作系统','2026秋','owner',?)",
                (now,),
            )
            db.execute("INSERT INTO course_members VALUES('c1','owner','TEACHER',?)", (now,))
            db.execute("INSERT INTO modules VALUES('cm1','c1','第一章',1)")
            db.execute("INSERT INTO points VALUES('cpt1','c1','cm1','进程','概念',1,1)")
            db.execute(
                "INSERT INTO mistake_images VALUES('img1','owner','c1','image/png',?,?)",
                (img_bytes, now),
            )
            db.execute(
                """INSERT INTO mistakes(id,learner_id,scope_id,point_id,stem,answer,cause,source,image_id,confirmed_at,updated_at)
                   VALUES('mk1','owner','c1','cpt1','错题干','错题答','概念不清','PHOTO','img1',?,?)""",
                (now, now),
            )
            db.execute(
                """INSERT INTO mistake_rounds(mistake_id,ordinal,round,understood_count,opened_at,status)
                   VALUES('mk1',1,1,0,?,'ACTIVE')""",
                (now,),
            )
            db.execute(
                "INSERT INTO wechat_bindings VALUES('app_demo','openid_demo','acc1',?)",
                (now,),
            )
            db.execute(
                """INSERT INTO audit_events(id,actor_id,action,target,created_at,reason)
                   VALUES('aud1','acc1','ACCOUNT_STATUS','acc1',?,'演练记录')""",
                (now,),
            )

    snapshot_dir = daily(source_path, tmp_path / f"backups-iter{iteration}")
    manifest = verify(snapshot_dir)
    assert manifest["summary"]["counts"]["answers"] == 1
    assert manifest["summary"]["counts"]["tutor_citations"] == 1

    restored_path = tmp_path / f"restored-iter{iteration}.sqlite3"
    with pytest.raises(BackupError, match="迭代不匹配"):
        rehearse(snapshot_dir, restored_path, iteration=3 - iteration)
    assert not restored_path.exists()

    summary = rehearse(snapshot_dir, restored_path, iteration=iteration)
    assert summary["activeOnly"] is True
    assert len(summary["migrations"]) == (5 if iteration == 1 else 11)
    assert summary["counts"]["answers"] == 1
    assert summary["counts"]["scheduled"] == 1
    assert summary["counts"]["tutor_citations"] == 1

    with sqlite3.connect(restored_path) as conn:
        # FTS5 重建后已下架版本词条必须彻底排除，仅生效版本词条可命中。
        archived_hits = conn.execute(
            "SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH 'deprecatedalpha'"
        ).fetchall()
        active_hits = conn.execute(
            "SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH 'activebeta'"
        ).fetchall()
        assert archived_hits == []
        assert len(active_hits) == 1
        # 历史引用与旧原件仍完整保留。
        assert (
            conn.execute("SELECT content FROM version_originals WHERE version_id='v_archived'").fetchone()[0]
            == b"deprecatedalpha"
        )
        assert (
            conn.execute("SELECT version_id FROM tutor_citations WHERE id='cit1'").fetchone()[0]
            == "v_archived"
        )
        if iteration == 2:
            assert summary["counts"]["mistakes"] == 1
            assert summary["counts"]["mistake_images"] == 1
            assert summary["counts"]["mistake_rounds"] == 1
            assert summary["counts"]["wechat_bindings"] == 1
            assert summary["counts"]["audit_events"] == 1


# ---------------------------------------------------------------------------
# 6. HTTPS 代理头/Cookie/安全响应头、两次幂等迁移与 CLI 入口校验
# ---------------------------------------------------------------------------


def test_https_security_headers_secure_cookie_origin_guard_and_idempotent_migrate(tmp_path, monkeypatch):
    db_path = tmp_path / "https-ops.sqlite3"
    database = Database(db_path)
    first = migrate(database)
    second = migrate(database)
    assert len(first) == 11
    assert second == []

    monkeypatch.setenv("MP_ALLOWED_HOSTS", "masterypath.example.edu,localhost,127.0.0.1")
    app = create_app(db_path, clock=MutableClock())

    with TestClient(app, base_url="https://masterypath.example.edu") as client:
        health = client.get(f"{API}/health")
        assert health.status_code == 200
        assert health.headers["strict-transport-security"] == "max-age=31536000"
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "SAMEORIGIN"
        assert health.headers["referrer-policy"] == "same-origin"
        assert health.headers["cache-control"] == "private, no-store"

        sess = client.get(f"{API}/session")
        assert sess.status_code == 200
        set_cookie = sess.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=strict" in set_cookie
        assert "secure" in set_cookie

        cross_origin = client.post(
            f"{API}/paths",
            json={"topic": "跨源拦截测试"},
            headers={"Origin": "https://evil.example.net"},
        )
        assert cross_origin.status_code == 403
        assert cross_origin.json()["code"] == "ORIGIN_DENIED"


def test_cli_entrypoints_capacity_and_availability_summarize(tmp_path):
    db_path = tmp_path / "cli-cap.sqlite3"
    migrate(Database(db_path))

    env = dict(os.environ)
    env["PYTHONPATH"] = "."
    cap = subprocess.run(
        [sys.executable, "-m", "deploy.capacity", "--database", str(db_path)],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    cap_data = json.loads(cap.stdout)
    assert cap_data["scenarios"]["pilot"]["onlineTotalGb"] == 17.55
    assert cap_data["scenarios"]["threeYear"]["onlineTotalGb"] == 307.32
    assert cap_data["measured"]["databaseFile"] == "cli-cap.sqlite3"
    assert str(tmp_path) not in cap.stdout

    ledger = tmp_path / "cli-probe.jsonl"
    ledger.write_text(
        json.dumps(
            {
                "minuteSlot": "2026-12-28T10:00+08:00",
                "checkedAt": "2026-12-28T10:00:05+08:00",
                "status": "OK",
                "latencyMs": 18.5,
                "httpStatus": 200,
                "stage": "verify_result",
                "timeoutSeconds": 5.0,
                "errorCode": None,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    avail = subprocess.run(
        [
            sys.executable,
            "-m",
            "deploy.availability",
            "summarize",
            "--ledger",
            str(ledger),
            "--start",
            "2026-12-28T10:00+08:00",
            "--end",
            "2026-12-28T10:01+08:00",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    avail_data = json.loads(avail.stdout)
    assert avail_data["observedMinutes"] == 2
    assert avail_data["succeededMinutes"] == 1
    assert avail_data["missedMinutes"] == 1
    assert avail_data["failedMinutes"] == 1
    assert avail_data["observedAvailabilityPct"] == 50.0
    assert avail_data["annualTargetPct"] == 99.0
    assert avail_data["certifiesAnnualTarget"] is False
