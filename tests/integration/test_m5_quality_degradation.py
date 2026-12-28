"""M5 AI 质量治理、引用核验与外部依赖全面降级集成测试（T-REF / T-COACH / T-ERR / T-QA）。

全部用例运行于真实 FastAPI 生产装配、临时 SQLite 与隔离测试替身，全程保持 MP_REMOTE_ENABLED=0，
不调用任何外部收费模型、不触碰仓库 .local/evaluation.sqlite3、不代表真实教师抽检或 P4/P5 计时。
"""

from __future__ import annotations

import json
import stat
import threading
from datetime import datetime, timedelta
from io import BytesIO
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from learning.library import create_engine
from learning.mistakes import images
from learning.providers import quota
from learning.providers.chat import Chat
from learning.providers.embedding import LocalEncoder
from learning.providers.remote import Endpoint, ProviderError
from learning.tutor import shared
from server.db import Database
from server.main import create_app
from server.wechat.adapter import ProviderFailure, provider
from server.wechat.dispatch import dispatch
from tests.server.wechat.conftest import Offline
from tools.classroom import (
    API,
    Account,
    classroom,
    create_course,
    get,
    join,
    login,
    new_user,
    publish,
    receive,
    request,
)
from tools.make_handouts import ROOT, make_pdf
from tools.rehearsal import BEIJING, Timeline, generate

_ENV_CLEANUP = (
    "MP_LLM_MODEL",
    "MP_LLM_BASE_URL",
    "MP_LLM_API_KEY",
    "MP_LLM_MODELS",
    "MP_EMBED_MODEL",
    "MP_EMBED_BASE_URL",
    "MP_EMBED_API_KEY",
    "MP_OCR_PROVIDER",
    "MP_OCR_URL",
    "MP_OCR_API_KEY",
    "MP_OCR_APPROVED_IMAGES",
    "MP_EVAL_LEDGER",
    "MP_DEEPSEEK_KEY_FILE",
)


@pytest.fixture(autouse=True)
def _force_offline(monkeypatch):
    for name in _ENV_CLEANUP:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")


def _parse_sse(response) -> list[tuple[str, dict]]:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events: list[tuple[str, dict]] = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        assert len(lines) == 2 and lines[0].startswith("event: ") and lines[1].startswith("data: ")
        events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events


def _ask_sse(client: TestClient, scope_id: str, question: str, **extra) -> list[tuple[str, dict]]:
    response = client.post(API + "/tutor/ask", json={"scopeId": scope_id, "question": question, **extra})
    return _parse_sse(response)


def _png_bytes(color: str = "white") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (320, 180), color).save(buf, format="PNG")
    return buf.getvalue()


def _draft_single(
    stem: str,
    *,
    answer: str = "A",
    explanation: str = "初答解析哨兵：根据就绪与阻塞队列定义判断。",
    direction: str = "方向哨兵：先区分资源等待与处理器分配。",
) -> dict:
    return {
        "kind": "SINGLE",
        "stem": stem,
        "options": [
            {"label": "A", "text": "破坏循环等待或按序申请资源"},
            {"label": "B", "text": "任意增加进程优先级"},
            {"label": "C", "text": "取消所有互斥约束"},
            {"label": "D", "text": "关闭中断屏蔽器"},
        ],
        "correctAnswer": answer,
        "explanation": explanation,
        "direction": direction,
    }


class _StubChat:
    """仅用于离线行为验证的受控对话替身。"""

    def __init__(self, *, streams=None, completions=None):
        self.model = "offline-test-double"
        self.endpoint = SimpleNamespace(url="", local=True)
        self._streams = list(streams or [])
        self._completions = list(completions or [])
        self.stream_calls: list[list[dict]] = []
        self.complete_calls: list[list[dict]] = []

    def stream(self, messages, *, timeout=15, max_tokens=900):
        self.stream_calls.append(messages)
        item = self._streams.pop(0)
        if isinstance(item, Exception):
            raise item
        for piece in item:
            if isinstance(piece, Exception):
                raise piece
            yield piece

    def complete(self, messages, *, as_json=False, timeout=15, max_tokens=1500):
        assert as_json and timeout > 0 and max_tokens > 0
        self.complete_calls.append(messages)
        item = self._completions.pop(0)
        if callable(item):
            item = item(messages)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)


class _SwitchableEncoder:
    """围绕内置无权重词元向量的可控故障与超时注入包装器。"""

    def __init__(self):
        self._base = LocalEncoder()
        self.name = self._base.name
        self.mode = "normal"
        self.release = threading.Event()

    def encode(self, texts, timeout=2.0):
        if self.mode == "unavailable":
            raise ProviderError("PROVIDER_UNAVAILABLE")
        if self.mode == "slow":
            # 超过检索层真实 2.0s 预算；调用结束由测试释放，避免残留后台线程。
            self.release.wait(timeout=2.6)
            return self._base.encode(texts, timeout)
        return self._base.encode(texts, timeout)


def _add_teacher_card(teacher: TestClient, scope: str, point_id: str, **fields) -> dict:
    payload = {
        "pointId": point_id,
        "kind": "SINGLE",
        "stem": fields.pop("stem"),
        "options": fields.pop(
            "options",
            [
                {"label": "A", "text": "正确结论项"},
                {"label": "B", "text": "干扰项一"},
                {"label": "C", "text": "干扰项二"},
                {"label": "D", "text": "干扰项三"},
            ],
        ),
        "correctAnswer": fields.pop("correctAnswer", "A"),
        "explanation": fields.pop("explanation", "教师题标准解析。"),
        "direction": fields.pop("direction", "回顾概念适用条件。"),
        **fields,
    }
    return request(teacher, "POST", f"/courses/{scope}/bank", 201, json=payload)


def test_tutor_empty_retrieval_and_fabricated_marker_filtering(tmp_path, monkeypatch):
    """T-REF / T-QA：无命中返回 EMPTY 且零虚构引用；虚构标号被服务端过滤。"""
    now = datetime(2026, 12, 30, 10, 0, tzinfo=BEIJING)
    clock = Timeline(now)
    app = create_app(tmp_path / "tutor.sqlite3", clock=clock)
    stub = _StubChat(
        streams=[
            ["这是一段通用原理说明，未命中时试图夹带虚构出处 [1][2]。"],
            ["调度器从就绪队列挑选任务 [1]，另有虚构标号 [2] 与 [99]。"],
            ["仅附带不存在的标号 [7][99]。"],
        ]
    )
    monkeypatch.setattr(shared, "get_chat", lambda db: stub)

    with TestClient(app, base_url="https://testserver") as client:
        get(client, "/session")
        lib = request(client, "POST", "/libraries", 201, json={"name": "个人讲义库"})
        path = request(
            client,
            "POST",
            "/paths",
            201,
            json={"topic": "操作系统", "goal": "掌握调度与引用核验", "libraryIds": [lib["id"]]},
        )
        saved = request(
            client,
            "PUT",
            f"/paths/{path['id']}",
            json={
                "topic": "操作系统",
                "goal": "掌握调度与引用核验",
                "libraryIds": [lib["id"]],
                "revision": path["revision"],
                "modules": [{"title": "进程管理", "points": [{"name": "进程调度", "type": "概念"}]}],
            },
        )
        point_id = saved["modules"][0]["points"][0]["id"]

        # 1. 资料库为空 / 无命中：明确返回 EMPTY，通用回答标注未引用资料且零虚构引用。
        empty_events = _ask_sse(client, path["id"], "什么是时间片轮转？", pointId=point_id)
        assert empty_events[0][0] == "start" and empty_events[0][1]["retrieval"] == "EMPTY"
        empty_text = "".join(p["text"] for kind, p in empty_events if kind == "delta")
        assert "[1]" not in empty_text and "[2]" not in empty_text
        assert not [p for kind, p in empty_events if kind == "citation"]
        assert empty_events[-1][0] == "done" and empty_events[-1][1]["status"] == "COMPLETE"
        assert "资料库中未找到相关内容" in empty_events[-1][1]["notice"]
        assert "未引用资料" in empty_events[-1][1]["notice"]

        # 2. 上传真实 PDF 后，混入合法 [1] 与虚构 [2][99]：仅保留真实绑定出处 [1]。
        pdf = make_pdf(8, "The scheduler selects a ready task from the ready queue.")
        uploaded = request(
            client,
            "POST",
            f"/libraries/{lib['id']}/documents",
            201,
            files={"file": ("lecture.pdf", pdf, "application/pdf")},
        )
        assert uploaded["status"] == "READY"

        mixed_events = _ask_sse(client, path["id"], "scheduler ready queue", pointId=point_id)
        assert mixed_events[0][1]["retrieval"] == "HIT"
        mixed_text = "".join(p["text"] for kind, p in mixed_events if kind == "delta")
        assert "[1]" in mixed_text and "[2]" not in mixed_text and "[99]" not in mixed_text
        citations = [p for kind, p in mixed_events if kind == "citation"]
        assert len(citations) == 1
        assert citations[0]["number"] == 1
        assert citations[0]["versionId"] == uploaded["versionId"]
        assert citations[0]["page"] == 8
        located = get(client, f"/tutor/citations/{citations[0]['citationId']}")
        assert located["versionId"] == uploaded["versionId"] and "scheduler" in located["text"]

        # 3. 仅有虚构标号 [7][99]：过滤后零引用，明确提示未引用资料。
        bogus_events = _ask_sse(client, path["id"], "scheduler", pointId=point_id)
        assert bogus_events[0][1]["retrieval"] == "HIT"
        bogus_text = "".join(p["text"] for kind, p in bogus_events if kind == "delta")
        assert "[7]" not in bogus_text and "[99]" not in bogus_text
        assert not [p for kind, p in bogus_events if kind == "citation"]
        assert "未引用资料" in bogus_events[-1][1]["notice"]

        items = get(client, f"/tutor/history?scopeId={path['id']}")["items"]
        assert len(items) == 3
        assert items[0]["citations"] == [] and items[2]["citations"] == []
        assert len(items[1]["citations"]) == 1 and items[1]["citations"][0]["number"] == 1


def test_vector_outage_and_timeout_degrade_to_scoped_keyword_and_retriever_fault(tmp_path, monkeypatch):
    """T-REF / T-QA：编码器不可用与 >2s 超时均同范围降级 KEYWORD，不跨班不回召旧版/下架版；检索故障明确提示。"""
    now = datetime(2026, 12, 30, 11, 0, tzinfo=BEIJING)
    clock = Timeline(now)
    db_path = tmp_path / "retrieval.sqlite3"
    admin_acc = Account("m5-admin", "系统管理员")
    teacher_acc = Account("m5-teacher", "林老师")
    s1_acc = Account("m5-student-1", "甲班学生")
    s2_acc = Account("m5-student-2", "乙班学生")
    clock.bootstrap(db_path, admin_acc)

    encoder = _SwitchableEncoder()
    engine = create_engine(encoder=encoder)
    app = create_app(db_path, engine=engine, clock=clock)

    with (
        TestClient(app, base_url="https://testserver") as admin,
        TestClient(app, base_url="https://testserver") as teacher,
        TestClient(app, base_url="https://testserver") as s1,
        TestClient(app, base_url="https://testserver") as s2,
    ):
        login(admin, admin_acc)
        new_user(teacher, teacher_acc)
        new_user(s1, s1_acc)
        new_user(s2, s2_acc)

        proof = make_pdf(1, "Synthetic course authorization proof")
        app_req = request(
            teacher,
            "POST",
            "/teacher-applications",
            201,
            files={"proof": ("proof.pdf", proof, "application/pdf")},
            data={"statement": "合成教学验证"},
        )
        request(
            admin,
            "POST",
            f"/admin/teacher-applications/{app_req['id']}/decision",
            json={"decision": "APPROVED", "reason": "核验通过"},
        )

        course_a = create_course(teacher, "操作系统甲班")
        course_b = create_course(teacher, "操作系统乙班")
        join(s1, course_a)
        join(s2, course_b)

        cat = request(
            teacher,
            "PUT",
            f"/courses/{course_a['id']}/catalog",
            json={
                "revision": 0,
                "chapters": [
                    {
                        "title": "调度",
                        "sections": [
                            {"title": "基础", "points": [{"name": "进程调度", "type": "概念"}]}
                        ],
                    }
                ],
            },
        )
        point_a = cat["chapters"][0]["sections"][0]["points"][0]["id"]

        lib_a = request(
            teacher, "POST", f"/courses/{course_a['id']}/libraries", 201, json={"name": "甲班资料库"}
        )
        lib_b = request(
            teacher, "POST", f"/courses/{course_b['id']}/libraries", 201, json={"name": "乙班资料库"}
        )

        # 甲班文档换版：v1 成为 ARCHIVED，v2 成为唯一生效版本；另有 doc_retired 已下架。
        v1 = request(
            teacher,
            "POST",
            f"/libraries/{lib_a['id']}/documents",
            201,
            files={
                "file": (
                    "notes.md",
                    b"# Old\nLEGACYV1ONLY scheduler old note.",
                    "text/markdown",
                )
            },
        )
        v2 = request(
            teacher,
            "POST",
            f"/libraries/{lib_a['id']}/documents",
            201,
            data={"documentId": v1["documentId"]},
            files={
                "file": (
                    "notes.md",
                    b"# Current\nACTIVEV2CURRENT scheduler selects ready task.",
                    "text/markdown",
                )
            },
        )
        retired = request(
            teacher,
            "POST",
            f"/libraries/{lib_a['id']}/documents",
            201,
            files={
                "file": (
                    "retired.md",
                    b"# Retired\nRETIREDDOCONLY scheduler removed note.",
                    "text/markdown",
                )
            },
        )
        request(teacher, "POST", f"/documents/{retired['documentId']}/archive", 204)

        # 乙班资料：甲班学生无权访问。
        request(
            teacher,
            "POST",
            f"/libraries/{lib_b['id']}/documents",
            201,
            files={
                "file": (
                    "class-b.md",
                    b"# Class B\nCLASSBSECRET scheduler private handout.",
                    "text/markdown",
                )
            },
        )

        # 基线向量检索正常命中甲班 v2。
        baseline = request(s1, "POST", f"/courses/{course_a['id']}/search", json={"query": "scheduler"})
        assert baseline["method"] == "VECTOR"
        assert [h["versionId"] for h in baseline["hits"]] == [v2["versionId"]]

        # 1. 编码器不可用：降级 KEYWORD，严守授权版本范围，不跨班、不召回旧版与下架文档。
        encoder.mode = "unavailable"
        mixed_query = "scheduler LEGACYV1ONLY RETIREDDOCONLY CLASSBSECRET"
        kw = request(s1, "POST", f"/courses/{course_a['id']}/search", json={"query": mixed_query})
        assert kw["method"] == "KEYWORD"
        assert len(kw["hits"]) == 1
        assert kw["hits"][0]["versionId"] == v2["versionId"]
        assert "ACTIVEV2CURRENT" in kw["hits"][0]["text"]
        for forbidden in ("LEGACYV1ONLY", "RETIREDDOCONLY", "CLASSBSECRET"):
            probe = request(s1, "POST", f"/courses/{course_a['id']}/search", json={"query": forbidden})
            assert probe["method"] == "KEYWORD" and probe["hits"] == []

        # 导师流同样记录 KEYWORD 降级并只绑定生效版本 v2。
        stub = _StubChat(streams=[["依据本班生效讲义，调度器选择就绪任务 [1]。"]])
        monkeypatch.setattr(shared, "get_chat", lambda db: stub)
        tutor_kw = _ask_sse(s1, course_a["id"], "scheduler", pointId=point_a)
        assert tutor_kw[0][1]["method"] == "KEYWORD" and tutor_kw[0][1]["retrieval"] == "HIT"
        cites = [p for kind, p in tutor_kw if kind == "citation"]
        assert len(cites) == 1 and cites[0]["versionId"] == v2["versionId"]

        # 2. 编码器超时（>2s）：同样自动降级 KEYWORD 且维持同一授权边界。
        encoder.release.clear()
        encoder.mode = "slow"
        started = monotonic()
        try:
            slow_kw = request(
                s1, "POST", f"/courses/{course_a['id']}/search", json={"query": mixed_query}
            )
            elapsed = monotonic() - started
        finally:
            encoder.release.set()
            encoder.mode = "normal"
        assert elapsed >= 1.95
        assert slow_kw["method"] == "KEYWORD"
        assert len(slow_kw["hits"]) == 1 and slow_kw["hits"][0]["versionId"] == v2["versionId"]
        assert "ACTIVEV2CURRENT" in slow_kw["hits"][0]["text"]
        cross_class = s1.post(API + f"/courses/{course_b['id']}/search", json={"query": "scheduler"})
        assert cross_class.status_code == 403 and cross_class.json()["code"] == "ACCESS_DENIED"

        # 3. 检索器整体故障：独立检索返回 503 RETRIEVAL_UNAVAILABLE，导师问答明确提示检索不可用。
        def broken_search(*args, **kwargs):
            raise RuntimeError("synthetic retriever outage")

        monkeypatch.setattr(engine, "search", broken_search)
        failed = s1.post(API + f"/courses/{course_a['id']}/search", json={"query": "scheduler"})
        assert failed.status_code == 503 and failed.json()["code"] == "RETRIEVAL_UNAVAILABLE"

        stub._streams.append(["检索暂不可用时的通用解释。"])
        tutor_down = _ask_sse(s1, course_a["id"], "scheduler", pointId=point_a)
        assert tutor_down[0][1]["method"] == "NONE" and tutor_down[0][1]["retrieval"] == "UNAVAILABLE"
        assert "检索暂不可用" in tutor_down[-1][1]["notice"]


def test_similar_teacher_priority_independent_solver_conflict_discard_and_report_lifecycle(
    tmp_path, monkeypatch
):
    """T-ERR / T-QA：教师题优先、独立求解不见初答、两轮冲突丢弃、报错立即停推与复核恢复。"""
    now = datetime(2026, 12, 30, 14, 0, tzinfo=BEIJING)
    clock = Timeline(now)
    with classroom(tmp_path / "quality.sqlite3", clock=clock, size=2, bootstrap=clock.bootstrap) as g:
        tree = get(g.teacher, f"/courses/{g.scope}/catalog")
        pts = {
            p["name"]: p["id"]
            for ch in tree["chapters"]
            for sec in ch["sections"]
            for p in sec["points"]
        }
        state_pt = pts["进程状态转换"]
        deadlock_pt = pts["死锁预防"]
        student = g.students[0]

        # 1. 教师题足够时优先抽教师题（origin == TEACHER），绝不调用模型。
        for i in range(3):
            _add_teacher_card(g.teacher, g.scope, state_pt, stem=f"状态转换教师题 {i + 1}")
        m_full = request(
            student,
            "POST",
            "/mistakes",
            201,
            json={
                "scopeId": g.scope,
                "pointId": state_pt,
                "stem": "进程挂起后进入何种状态？",
                "answer": "运行态",
            },
        )["mistakeId"]

        def forbid_chat(db):
            pytest.fail("教师题数量足够时不应触发模型生成。")

        monkeypatch.setattr(shared, "get_chat", forbid_chat)
        full_res = request(student, "POST", f"/mistakes/{m_full}/similar", 201, json={"count": 3})
        assert len(full_res["items"]) == 3
        assert all(item["origin"] == "TEACHER" for item in full_res["items"])

        # 2. 无教师题且两轮复核均冲突：最多重试一次（4 次调用），丢弃缺额并明确提示回看资料。
        m_deadlock = request(
            student,
            "POST",
            "/mistakes",
            201,
            json={
                "scopeId": g.scope,
                "pointId": deadlock_pt,
                "stem": "原错题干哨兵_DEADLOCK",
                "answer": "学生初答哨兵_DEADLOCK",
            },
        )["mistakeId"]
        conflict_only = _StubChat(
            completions=[
                _draft_single("死锁冲突第一轮题干？", answer="A"),
                {"answer": "B"},
                _draft_single("死锁冲突第二轮题干？", answer="A"),
                {"answer": "C"},
            ]
        )
        monkeypatch.setattr(shared, "get_chat", lambda db: conflict_only)
        empty_similar = request(
            student, "POST", f"/mistakes/{m_deadlock}/similar", 201, json={"count": 1}
        )
        assert len(conflict_only.complete_calls) == 4
        assert empty_similar["items"] == [] and "回看" in empty_similar["notice"]

        # 3. 1 道教师题 + 1 道缺额：首次冲突后最多再试一次并成功；核验独立求解上下文不含初答。
        _add_teacher_card(g.teacher, g.scope, deadlock_pt, stem="死锁预防基础教师题")
        gap_chat = _StubChat(
            completions=[
                _draft_single("缺额首轮生成题干？", answer="A", explanation="初答解析哨兵_1"),
                {"answer": "B"},  # 首次复核冲突
                _draft_single("缺额复试通过题干？", answer="A", explanation="初答解析哨兵_2"),
                {"answer": "A"},  # 第二轮独立求解通过
            ]
        )
        monkeypatch.setattr(shared, "get_chat", lambda db: gap_chat)
        mixed = request(student, "POST", f"/mistakes/{m_deadlock}/similar", 201, json={"count": 2})
        assert len(gap_chat.complete_calls) == 4
        assert [c["origin"] for c in mixed["items"]] == ["TEACHER", "AI"]
        assert mixed["notice"].startswith("AI 生成，仅供参考")

        # 逐条核验传给独立求解模型的上下文：无历史消息、无初答/解析/方向/学生作答。
        for solver_messages in (gap_chat.complete_calls[1], gap_chat.complete_calls[3]):
            assert [m["role"] for m in solver_messages] == ["system", "user"]
            payload = json.loads(solver_messages[-1]["content"])
            assert set(payload) == {"知识点", "题型", "题干", "选项"}
            raw = json.dumps(solver_messages, ensure_ascii=False)
            for forbidden in (
                "correctAnswer",
                "学生初答哨兵_DEADLOCK",
                "原错题干哨兵_DEADLOCK",
                "初答解析哨兵_1",
                "初答解析哨兵_2",
                "方向哨兵",
            ):
                assert forbidden not in raw

        # 4. 有教师题但缺额两轮均冲突：丢弃缺额、绝不发起第 3 轮，仅保留教师题。
        discard_chat = _StubChat(
            completions=[
                _draft_single("两轮冲突丢弃一？", answer="A"),
                {"answer": "B"},
                _draft_single("两轮冲突丢弃二？", answer="A"),
                {"answer": "D"},
            ]
        )
        monkeypatch.setattr(shared, "get_chat", lambda db: discard_chat)
        teacher_only = request(
            student, "POST", f"/mistakes/{m_deadlock}/similar", 201, json={"count": 2}
        )
        assert len(discard_chat.complete_calls) == 4
        assert [c["origin"] for c in teacher_only["items"]] == ["TEACHER"]
        assert "教师题" in teacher_only["notice"]

        # 5. 对 AI 生成题报错：立即停推（不再被抽到、原题不可提交）；修正并独立复核后恢复可用。
        ai_card = next(c for c in mixed["items"] if c["origin"] == "AI")
        report = request(
            student,
            "POST",
            "/feedback/report",
            201,
            json={"attemptId": ai_card["attemptId"], "reason": "条件描述需更严谨"},
        )
        assert report["quarantined"] and report["canCorrect"] and report["status"] == "OPEN"
        # 原报错题立即不可提交
        blocked_submit = student.post(
            API + "/attempts/submit", json={"attemptId": ai_card["attemptId"], "answer": "A"}
        )
        assert blocked_submit.status_code == 409 and blocked_submit.json()["code"] == "CARD_UNAVAILABLE"

        # 再次同类题补缺若模型输出同一被报错题干，服务端立即拦截停推，仅保留教师题。
        repeat_chat = _StubChat(
            completions=[
                _draft_single("缺额复试通过题干？", answer="A"),
                {"answer": "A"},
            ]
        )
        monkeypatch.setattr(shared, "get_chat", lambda db: repeat_chat)
        paused = request(student, "POST", f"/mistakes/{m_deadlock}/similar", 201, json={"count": 2})
        assert [c["origin"] for c in paused["items"]] == ["TEACHER"]
        assert len(repeat_chat.complete_calls) == 1  # 在进入求解前已被 blocked_generations 拦停

        # 提交修订稿，先验复核冲突仍保持停推，再经独立复核通过恢复并生成替代版本。
        report_url = f"/feedback/reports/{report['id']}"
        revised = _draft_single(
            "缺额复试通过题干？", answer="A", explanation="修订并经独立复核后的标准解析"
        )
        corrected = request(student, "POST", report_url + "/correct", json=revised)
        assert corrected["status"] == "CORRECTED"

        review_chat = _StubChat(completions=[{"answer": "B"}, {"answer": "A"}])
        monkeypatch.setattr(shared, "get_chat", lambda db: review_chat)
        conflict_review = student.post(API + report_url + "/review", json={})
        assert conflict_review.status_code == 409 and conflict_review.json()["code"] == "REVIEW_CONFLICT"

        resolved = request(student, "POST", report_url + "/review", json={})
        assert resolved["status"] == "RESOLVED" and not resolved["quarantined"]
        assert resolved["replacementVersion"] != ai_card["cardVersion"]
        assert "修订并经独立复核后的标准解析" not in json.dumps(
            review_chat.complete_calls[-1], ensure_ascii=False
        )

        # 原作答重练拿到新替代版，旧版标记 RETIRED，提交新卡返回修订后解析，同类题池也解除停推。
        resumed = request(student, "POST", f"/attempts/{ai_card['attemptId']}/retry", 201, json={})
        assert resumed["cardVersion"] == resolved["replacementVersion"]
        assert get(student, f"/attempts/{ai_card['attemptId']}")["card"]["status"] == "RETIRED"
        graded = request(
            student, "POST", "/attempts/submit", json={"attemptId": resumed["attemptId"], "answer": "A"}
        )
        assert graded["result"] == "correct" and graded["explanation"] == "修订并经独立复核后的标准解析"
        recovered_chat = _StubChat(completions=[revised, {"answer": "A"}])
        monkeypatch.setattr(shared, "get_chat", lambda db: recovered_chat)
        redrawn = request(student, "POST", f"/mistakes/{m_deadlock}/similar", 201, json={"count": 2})
        assert [c["origin"] for c in redrawn["items"]] == ["TEACHER", "AI"]
        assert redrawn["items"][1]["cardVersion"] == resolved["replacementVersion"]

        # 6. 额外验证简答题修订复核：唯一标准答案哨兵绝不出现在传给独立求解模型的上下文中。
        path = request(student, "POST", "/paths", 201, json={"topic": "个人自查", "goal": "复核校验"})
        saved_path = request(
            student,
            "PUT",
            f"/paths/{path['id']}",
            json={
                "topic": "个人自查",
                "goal": "复核校验",
                "libraryIds": [],
                "revision": path["revision"],
                "modules": [{"title": "基础", "points": [{"name": "死锁检测", "type": "概念"}]}],
            },
        )
        p_point = saved_path["modules"][0]["points"][0]["id"]
        short_chat = _StubChat(
            completions=[
                {
                    "kind": "SHORT",
                    "stem": "银行家算法用于避免什么现象？",
                    "options": [],
                    "correctAnswer": "INITIAL_KEY_901",
                    "explanation": "初答解析哨兵",
                    "direction": "方向",
                },
                {"answer": "REVISED_UNIQUE_KEY_9421"},
            ]
        )
        monkeypatch.setattr(shared, "get_chat", lambda db: short_chat)
        short_card = request(
            student,
            "POST",
            "/practice",
            201,
            json={"scopeId": path["id"], "pointId": p_point, "kind": "SHORT"},
        )
        short_rep = request(
            student,
            "POST",
            "/feedback/report",
            201,
            json={"attemptId": short_card["attemptId"], "reason": "修订标准答案"},
        )
        request(
            student,
            "POST",
            f"/feedback/reports/{short_rep['id']}/correct",
            json={
                "kind": "SHORT",
                "stem": "银行家算法用于避免什么现象？",
                "options": [],
                "correctAnswer": "REVISED_UNIQUE_KEY_9421",
                "explanation": "修正后解析哨兵",
                "direction": "思考安全序列",
            },
        )
        short_ok = request(student, "POST", f"/feedback/reports/{short_rep['id']}/review", json={})
        assert short_ok["status"] == "RESOLVED"
        solver_wire = json.dumps(short_chat.complete_calls[-1], ensure_ascii=False)
        assert "REVISED_UNIQUE_KEY_9421" not in solver_wire
        assert "INITIAL_KEY_901" not in solver_wire
        assert "修正后解析哨兵" not in solver_wire


def test_br13_assignment_restriction_preserved_across_mistakes_and_variants(tmp_path, monkeypatch):
    """BR-13 / T-HW / T-ERR：原作业受限期间，错题、变式与问答流均保持不泄题，截止后才开放解析。"""
    t0 = datetime(2026, 12, 30, 18, 0, tzinfo=BEIJING)
    deadline = datetime(2026, 12, 30, 20, 0, tzinfo=BEIJING)
    extended = datetime(2026, 12, 31, 20, 0, tzinfo=BEIJING)
    clock = Timeline(t0)

    with classroom(tmp_path / "br13.sqlite3", clock=clock, size=2, bootstrap=clock.bootstrap) as g:
        student = g.students[0]
        hw = publish(g.teacher, g.scope, [g.versions["SHORT"]], t0, deadline, hint=True)
        # 新增一道安全教师题与一道在解析中变相泄题（全角 FCFS）的教师题。
        safe_card = _add_teacher_card(
            g.teacher,
            g.scope,
            g.point_id,
            kind="SHORT",
            options=[],
            stem="处于就绪队列的进程等待分配哪项核心资源？",
            correctAnswer="处理器",
            explanation="就绪进程等待处理器调度。",
        )
        leaking_card = _add_teacher_card(
            g.teacher,
            g.scope,
            g.point_id,
            kind="SHORT",
            options=[],
            stem="某调度算法解析含受限答案",
            correctAnswer="SJF",
            explanation="对比先来先服务即 ＦＣＦＳ 策略。",
        )

        # 学生在作业期内答错并带入错题本。
        entered = receive(student, hw["id"], g.versions["SHORT"])["card"]
        wrong_fb = request(
            student, "POST", "/attempts/submit", json={"attemptId": entered["attemptId"], "answer": "RR"}
        )
        assert wrong_fb["result"] == "incorrect"
        assert "correctAnswer" not in wrong_fb and "explanation" not in wrong_fb

        mistake_id = request(
            student,
            "POST",
            "/mistakes",
            201,
            json={
                "scopeId": g.scope,
                "pointId": g.point_id,
                "attemptId": entered["attemptId"],
                "stem": entered["stem"],
                "answer": "RR",
            },
        )["mistakeId"]

        # 教师延期至次日 20:00；原截止时刻仍处于受限期内。
        clock.time = datetime(2026, 12, 30, 19, 50, tzinfo=BEIJING)
        request(
            g.teacher,
            "POST",
            f"/assignments/{hw['id']}/extend",
            json={"deadline": extended.isoformat()},
        )
        clock.time = deadline

        def forbid_chat(db):
            pytest.fail("作业受限期间的错题变式与问答不应调用模型。")

        monkeypatch.setattr(shared, "get_chat", forbid_chat)

        # 同类题过滤泄题卡、不调模型，仅签发安全教师题并继承原 assignmentId。
        sim = request(student, "POST", f"/mistakes/{mistake_id}/similar", 201, json={"count": 3})
        returned_versions = {item["cardVersion"] for item in sim["items"]}
        assert leaking_card["cardVersion"] not in returned_versions
        assert safe_card["cardVersion"] in returned_versions
        assert all(
            item["origin"] == "TEACHER" and item["assignmentId"] == hw["id"] for item in sim["items"]
        )
        variant = next(item for item in sim["items"] if item["cardVersion"] == safe_card["cardVersion"])

        # 变式题在延期截止前作答同样不得泄露答案与解析。
        v_fb = request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": variant["attemptId"], "answer": "内存"},
        )
        assert v_fb["result"] == "incorrect"
        assert "correctAnswer" not in v_fb and "explanation" not in v_fb

        # 绑定该作业的导师问答仅给安全提示方向，零引用且不泄题。
        events = _ask_sse(
            student,
            g.scope,
            "请告诉我作业里这题的标准答案是什么？",
            pointId=g.point_id,
            assignmentId=hw["id"],
            attemptId=entered["attemptId"],
        )
        assert "作业提示模式已启用" in events[-1][1]["notice"]
        assert not [p for k, p in events if k == "citation"]
        assert "FCFS" not in json.dumps(events, ensure_ascii=False)

        # 越过最新截止后，重发同一标识可按权查看解析，原评分快照不变。
        clock.time = extended
        after = request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": variant["attemptId"], "answer": "内存"},
        )
        assert after["result"] == "incorrect" and after["correctAnswer"] == "处理器"


def test_table_5_1_full_external_outage_and_rate_limit_preserves_submission(tmp_path, monkeypatch):
    """V3.3 表 5-1 全面断网降级：LLM/OCR/微信全部不可用时本地功能完整可用；60s/10 次限流不影响交卷结算。"""
    now = datetime(2026, 12, 30, 19, 0, tzinfo=BEIJING)
    clock = Timeline(now)
    db_path, users = generate(tmp_path / "outage", now)
    app = create_app(db_path, clock=clock)
    gateway = Offline()
    app.dependency_overrides[provider] = lambda: gateway

    with (
        TestClient(app, base_url="https://testserver") as student,
        TestClient(app, base_url="https://testserver") as teacher,
    ):
        login(student, users["student1"])
        login(teacher, users["teacher"])

        # === A. 模型全面断开（MP_REMOTE_ENABLED=0，无外部模型配置）===
        personal_path = get(student, "/paths")["items"][0]
        path_id = personal_path["id"]
        course_id = next(c for c in get(student, "/courses")["items"] if c["name"] == "操作系统原理")[
            "id"
        ]
        filters = {"scopeId": course_id, "start": "2026-12-23", "end": "2026-12-30"}

        # 地图草稿与报告建议明确降级，不破坏本地数据。
        draft_resp = student.post(API + "/maps/draft", json={"scopeId": path_id})
        assert draft_resp.status_code == 503 and draft_resp.json()["code"] == "MODEL_UNAVAILABLE"
        assert (
            request(teacher, "POST", "/reports/classroom/advice", json=filters)["status"]
            == "UNAVAILABLE"
        )

        # 1) 本地知识地图编辑正常。
        updated_modules = [
            {
                "id": mod["id"],
                "title": mod["title"],
                "points": [
                    {"id": p["id"], "name": p["name"], "type": p["type"], "active": p["active"]}
                    for p in mod["points"]
                ],
            }
            for mod in personal_path["modules"]
        ]
        updated_modules[0]["points"].append({"name": "中断处理", "type": "流程"})
        edited = request(
            student,
            "PUT",
            f"/paths/{path_id}",
            json={
                "topic": personal_path["topic"],
                "goal": personal_path["goal"],
                "libraryIds": personal_path["libraryIds"],
                "revision": personal_path["revision"],
                "modules": updated_modules,
            },
        )
        assert edited["revision"] == personal_path["revision"] + 1
        interrupt_pt = next(p["id"] for p in edited["modules"][0]["points"] if p["name"] == "中断处理")

        # 2) 模型断开时问答降级展示核验原文并保存引用，历史问答与引用回看均正常。
        degraded = _ask_sse(student, path_id, "就绪队列 时间片 轮转调度", pointId=interrupt_pt)
        assert degraded[-1][1]["status"] == "DEGRADED"
        assert "导师服务暂不可用" in degraded[-1][1]["notice"]
        cites = [p for kind, p in degraded if kind == "citation"]
        assert cites
        hist = get(student, f"/tutor/history?scopeId={path_id}")["items"]
        assert hist and hist[-1]["citations"]
        cite_detail = get(student, f"/tutor/citations/{cites[0]['citationId']}")
        assert cite_detail["versionId"] == cites[0]["versionId"] and cite_detail["text"]

        # 3) 自建自测卡判分与 BR-09 进度计算正常。
        self_card_1 = request(
            student,
            "POST",
            f"/paths/{path_id}/cards",
            201,
            json={
                "pointId": interrupt_pt,
                "kind": "SHORT",
                "stem": "响应外部设备中断后首先保存什么现场？",
                "correctAnswer": "处理器上下文",
                "explanation": "中断返回时需要恢复原上下文。",
            },
        )
        fb1 = request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": self_card_1["attemptId"], "answer": "处理器上下文"},
        )
        assert fb1["result"] == "correct" and fb1["mastery"] == pytest.approx(0.2)
        assert datetime.fromisoformat(fb1["dueAt"]) == clock.time + timedelta(days=1)

        # 4) 班级/个人统计报告（不含建议）及个人 PDF 导出正常。
        class_report = teacher.get(API + "/reports/classroom", params=filters).json()
        assert class_report["status"] == "READY" and class_report["points"]
        personal_report = student.get(API + "/reports/personal", params=filters).json()
        assert personal_report["status"] == "READY" and personal_report["reviews"]["rate"] == 0.5
        pdf_resp = student.get(API + "/reports/personal.pdf", params=filters)
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers["content-type"] == "application/pdf"
        assert pdf_resp.content.startswith(b"%PDF-")

        # 5) 到期复习清单正常。
        due_before = get(student, "/reviews")
        assert due_before["items"]

        # === B. OCR 失败与超 5 秒（服务端限时）降级：保留原图、转手输并保存已填内容 ===
        png_fail = _png_bytes("white")
        png_timeout = _png_bytes("ivory")

        def ocr_fail(*args, **kwargs):
            raise ProviderError("OCR_FAILED")

        monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=ocr_fail))
        res_fail = request(
            student,
            "POST",
            "/mistakes/ocr",
            data={"scopeId": course_id},
            files={"file": ("fail.png", png_fail, "image/png")},
        )
        assert res_fail["code"] == "OCR_FAILED" and res_fail["text"] == "" and res_fail["notice"]
        assert student.get(API + f"/mistakes/images/{res_fail['imageId']}").content == png_fail

        ocr_release = threading.Event()

        def ocr_slow(*args, **kwargs):
            ocr_release.wait(timeout=1.0)
            return "不会在超时后采用"

        monkeypatch.setattr(images, "OCR_SECONDS", 0.05)
        monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=ocr_slow))
        try:
            res_timeout = request(
                student,
                "POST",
                "/mistakes/ocr",
                data={"scopeId": course_id},
                files={"file": ("slow.png", png_timeout, "image/png")},
            )
        finally:
            ocr_release.set()
        assert res_timeout["code"] == "OCR_TIMEOUT" and res_timeout["text"] == ""
        assert "原图已保留" in res_timeout["notice"]
        assert student.get(API + f"/mistakes/images/{res_timeout['imageId']}").content == png_timeout

        # 手动录题保留上传原图与已填内容，分类推荐在断模型时提示手选。
        course_pt = get(student, f"/mistakes?scopeId={course_id}")["items"][0]["pointId"]
        draft_inputs = {
            "scopeId": course_id,
            "pointId": course_pt,
            "stem": "离线手输：分页存储中快表 TLB 的作用是什么？",
            "answer": "缓存最近访问的页表项",
        }
        suggest = request(student, "POST", "/mistakes/suggest", json=draft_inputs)
        assert suggest["notice"] and suggest["cause"] is None
        manual_inputs = draft_inputs | {"cause": "概念不清", "imageId": res_timeout["imageId"]}
        saved_mistake = request(student, "POST", "/mistakes", 201, json=manual_inputs)
        # 重访确认稿不再次触发 OCR，且完整保留手输内容与已上传原图。
        monkeypatch.setattr(images, "create_ocr", lambda: pytest.fail("重访确认稿不应再次触发 OCR。"))
        detail = get(student, f"/mistakes/{saved_mistake['mistakeId']}")
        assert detail["stem"] == manual_inputs["stem"]
        assert detail["answer"] == manual_inputs["answer"]
        assert detail["cause"] == "概念不清"
        assert detail["imageId"] == res_timeout["imageId"]
        assert detail["round"] == 1

        # === C. 微信平台不可用：站内复习清单独立可用且排期不变，Web 密码登录不受影响 ===
        request(student, "POST", "/wechat/bind", json={"code": gateway.grant_code(), "confirm": True})
        grant = request(
            student, "POST", "/wechat/subscription/challenge", json={"code": gateway.grant_code()}
        )
        request(
            student,
            "POST",
            "/wechat/subscription",
            json={"grantId": grant["grantId"], "enabled": True, "result": "accept"},
        )

        def wx_down():
            raise ProviderFailure("UNAVAILABLE")

        gateway.send_hook = wx_down
        db = Database(db_path)
        assert dispatch(db, gateway, clock, send=True)["counts"]["FAILED"] == 1
        assert get(student, "/reviews") == due_before
        with TestClient(app, base_url="https://testserver") as fresh_web:
            assert (
                login(fresh_web, users["student1"])["learnerId"] == get(student, "/auth/me")["learnerId"]
            )
            assert get(fresh_web, "/reviews") == due_before

        # === D. 滚动 60 秒 10 次主动 AI 请求限流：第 11 次被拒，提交题卡正常成功并按 BR-09 结算 ===
        # 推进 70 秒开启干净的 60 秒限流统计窗口。
        clock.time = now + timedelta(seconds=70)
        rate_card_ok = request(
            student,
            "POST",
            f"/paths/{path_id}/cards",
            201,
            json={
                "pointId": interrupt_pt,
                "kind": "SHORT",
                "stem": "限流期间验证交卷：保存现场后由什么指向处理程序？",
                "correctAnswer": "中断向量表",
            },
        )
        rate_card_wrong = request(
            student,
            "POST",
            f"/paths/{path_id}/cards",
            201,
            json={
                "pointId": interrupt_pt,
                "kind": "SHORT",
                "stem": "限流期间验证错题重排：中断返回指令是什么？",
                "correctAnswer": "IRET",
            },
        )

        # 触发 10 次主动 AI 请求：1 次教练新建 + 1 次教练推进 + 8 次导师提问 = 10 次。
        run = request(student, "POST", "/coach/runs", json={"scopeId": path_id, "pointId": interrupt_pt})
        stepped = request(student, "POST", f"/coach/runs/{run['runId']}/step", json={"expectedStep": 0})
        assert stepped["status"] == "FAILED" and stepped["reason"] == "MODEL_UNAVAILABLE"
        for i in range(8):
            events = _ask_sse(student, path_id, f"限流窗口第 {i + 3} 次提问", pointId=interrupt_pt)
            assert events[-1][0] == "done"

        # 第 11 次导师和教练请求均返回 429 RATE_LIMITED，提示等待且仍可交卷。
        limited_tutor = student.post(
            API + "/tutor/ask",
            json={"scopeId": path_id, "pointId": interrupt_pt, "question": "第 11 次提问"},
        )
        assert limited_tutor.status_code == 429
        assert limited_tutor.json()["code"] == "RATE_LIMITED"
        assert "仍可交卷" in limited_tutor.json()["message"]

        limited_coach = student.post(
            API + "/coach/runs", json={"scopeId": path_id, "pointId": interrupt_pt}
        )
        assert limited_coach.status_code == 429
        assert limited_coach.json()["code"] == "RATE_LIMITED"

        # 限流生效当下立即交卷：连续第 2 次答对，按 BR-09 掌握度 0.20 -> 0.40、间隔 6 天！
        fb2 = request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": rate_card_ok["attemptId"], "answer": "中断向量表"},
        )
        assert fb2["result"] == "correct" and fb2["mastery"] == pytest.approx(0.4)
        assert datetime.fromisoformat(fb2["dueAt"]) == clock.time + timedelta(days=6)

        # 限流生效当下再答错一题：按 BR-09 掌握度 0.40 -> 0.30，10 分钟后进入站内复习清单。
        fb3 = request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": rate_card_wrong["attemptId"], "answer": "JMP"},
        )
        assert fb3["result"] == "incorrect" and fb3["mastery"] == pytest.approx(0.3)
        base_submit = clock.time
        clock.time = base_submit + timedelta(minutes=9, seconds=59)
        assert not any(item["pointId"] == interrupt_pt for item in get(student, "/reviews")["items"])
        clock.time = base_submit + timedelta(minutes=10)
        assert any(item["pointId"] == interrupt_pt for item in get(student, "/reviews")["items"])

        # 窗口滑出 60 秒后，主动 AI 请求恢复受理。
        recovered = _ask_sse(student, path_id, "窗口恢复后提问", pointId=interrupt_pt)
        assert recovered[-1][0] == "done"


def test_quota_lock_blocks_outbound_at_limit_without_touching_repo_ledger(tmp_path, monkeypatch):
    """额度锁保护：临时库达到 used == limit 时预留即抛 QuotaError，绝不放行外发，不触碰真实计数库。"""
    repo_ledger = (ROOT / ".local/evaluation.sqlite3").resolve()
    ledger = (tmp_path / "isolated-eval.sqlite3").resolve()
    assert ledger != repo_ledger

    quota.create(ledger, 2)
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert quota.status(ledger) == (0, 2)
    with pytest.raises(FileExistsError):
        quota.create(ledger, 10)

    # 非授权主机与非授权路径必须被拒且不消耗额度。
    with pytest.raises(quota.QuotaError):
        quota.charge(ledger, httpx.Request("POST", "https://example.invalid/chat/completions"))
    with pytest.raises(quota.QuotaError):
        quota.charge(ledger, httpx.Request("POST", "https://api.deepseek.com/embeddings"))
    assert quota.status(ledger) == (0, 2)

    # 消耗满 2/2 额度。
    assert quota.status(ledger, reserve="chat/completions") == (1, 2)
    quota.charge(ledger, httpx.Request("GET", "https://api.deepseek.com/models"))
    assert quota.status(ledger) == (2, 2)

    # 达到上限后，直接预留与 HTTP charge 均抛出 QuotaError。
    with pytest.raises(quota.QuotaError):
        quota.status(ledger, reserve="chat/completions")
    with pytest.raises(quota.QuotaError):
        quota.charge(ledger, httpx.Request("POST", "https://api.deepseek.com/chat/completions"))

    # 经由生产 Endpoint / Chat 发起请求时，在进入传输层前即被拦截，0 次外发。
    def fail_transport(_request):
        pytest.fail("额度已满时绝不允许放行任何外发请求。")

    monkeypatch.setenv("MP_EVAL_LEDGER", str(ledger))
    endpoint = Endpoint(
        "https://api.deepseek.com/chat/completions",
        "synthetic-key",
        True,
        httpx.MockTransport(fail_transport),
    )
    chat = Chat(endpoint, "deepseek-chat")
    with pytest.raises(ProviderError, match="^VERIFICATION_LIMIT$"):
        chat.complete([{"role": "user", "content": "请回答操作系统调度概念"}])
    assert quota.status(ledger) == (2, 2)
