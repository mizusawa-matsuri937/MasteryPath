import json
from io import BytesIO

import pytest
from pypdf import PdfReader

from learning.providers.remote import ProviderError
from server.reports import advice, pdf
from server.reports.statistics import personal

from .history import END, answer, instant, mistake, question
from .test_statistics import API, PERIOD, QUERY


class Captured:
    def __init__(self, response, callback=None):
        self.response = response
        self.callback = callback
        self.calls = []

    def complete(self, messages, **options):
        self.calls.append(messages)
        if self.callback:
            self.callback()
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def test_http_scope_owner_only_strict_dates_and_empty_states(room):
    store, enter = room
    guest = enter(None)
    assert guest.get(API + "scopes").status_code == 401
    assert guest.get(API + "personal", params=QUERY).status_code == 401
    with store.transaction(write=True) as db:
        db.execute("INSERT INTO scopes VALUES('mine','PATH')")
        db.execute(
            "INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('mine','s1','私有路径','',1,?)",
            (instant(27),),
        )
    student = enter("s1")
    choices = student.get(API + "scopes").json()
    assert choices["today"] == "2026-12-30"
    assert [s["role"] for s in choices["items"]] == ["OWNER", "STUDENT"]
    result = student.get(API + "personal", params=QUERY)
    assert result.status_code == 200 and result.json()["status"] == "EMPTY"
    assert result.json()["reviews"] == {"due": 0, "completed": 0, "rate": None}
    assert student.post(API + "personal/advice", json=QUERY).json() == {"status": "EMPTY", "text": None}
    assert student.get(API + "personal", params=QUERY | {"scopeId": "mine"}).status_code == 200
    for bad in (
        {"start": "2026-12-31"},
        {"end": "2026-12-31"},
        {"start": "2026-02-29"},
        {"start": "20261223"},
        {"start": "2026-W51-3"},
        {"end": "2026-12-22T00:00:00+08:00"},
    ):
        assert student.get(API + "personal", params=QUERY | bad).json()["code"] == "INVALID_RANGE"
    assert student.get(API + "personal", params=QUERY | {"learnerId": "s2"}).status_code == 422
    for user in ("s2", "teacher", "admin", "helper"):
        client = enter(user)
        for resource in ("personal", "personal.pdf"):
            assert client.get(API + resource, params=QUERY | {"scopeId": "mine"}).status_code == 403
        if user != "teacher":
            assert client.get(API + "classroom", params=QUERY).status_code == 403
            assert client.post(API + "classroom/advice", json=QUERY).status_code == 403
    teacher = enter("teacher")
    assert teacher.get(API + "classroom", params=QUERY).json()["status"] == "EMPTY"
    assert teacher.get(API + "personal", params=QUERY).status_code == 403
    assert enter("helper").get(API + "scopes").json()["items"] == []


def test_classroom_disclosure_payload_only_contains_public_fields_and_no_text(room, monkeypatch):
    store, enter = room
    teacher = enter("teacher")
    with store.transaction(write=True) as db:
        for i in range(1, 5):
            answer(db, f"s{i}", "p1", instant(27), "correct")
        mistake(db, "s1", "计算失误", instant(26))
    assert teacher.get(API + "classroom", params=QUERY).json()["status"] == "HIDDEN"
    assert teacher.post(API + "classroom/advice", json=QUERY).json() == {"status": "EMPTY", "text": None}
    with store.transaction(write=True) as db:
        answer(db, "s5", "p1", instant(28), "incorrect")
        for i in range(1, 6):
            question(db, f"s{i}", "有权可见的点名", instant(26))
    report = teacher.get(API + "classroom", params=QUERY).json()
    assert report["status"] == "READY" and report["points"][0]["mastery"] == 0.16
    assert report["hidden"]["causes"] and not report["causes"]
    assert report["topics"] == [{"name": "有权可见的点名", "count": 5}]
    content = json.dumps(report, ensure_ascii=False)
    for forbidden in (
        "s1",
        "计算失误",
        "不可披露",
        "learnerId",
        "course_members",
        "teacher-account",
        "answer",
    ):
        assert forbidden not in content
    stub = Captured('{"text":"建议用情境练习帮助学生梳理关键概念。"}')
    monkeypatch.setattr(advice.settings, "chat", lambda db: stub)
    reply = teacher.post(API + "classroom/advice", json=QUERY).json()
    assert reply == {"status": "READY", "text": "建议用情境练习帮助学生梳理关键概念。"}
    [messages] = stub.calls
    sent = messages[-1]["content"]
    assert "0.16" in sent
    for forbidden in (
        "alpha",
        "操作系统",
        "进程调度",
        "账号",
        "s1",
        "有权可见的点名",
        "计算失误",
        "不可披露",
    ):
        assert forbidden not in sent


@pytest.mark.parametrize(
    "invalid",
    [
        ProviderError("MODEL_UNAVAILABLE"),
        TimeoutError(),
        "{}",
        '{"text":"掌握度为 98%，请复习。"}',
        '{"text":"你已掌握百分之八十。"}',
        '{"text":"复习完成七成，继续加油。"}',
        '{"text":"你的掌握度为零，请回看讲义。"}',
        '{"text":"复习完成率仅为一半，请调整复习计划。"}',
        '{"text":"答题人数为全员，请继续练习。"}',
        '{"text":"请联系微信号进行复习。"}',
        '{"text":"可以持续练习。","mastery":1}',
        '{"text":"<script>复习</script>"}',
    ],
)
def test_model_failure_and_numeric_claims_do_not_change_statistics(room, monkeypatch, invalid):
    store, enter = room
    student = enter("s1")
    with store.transaction(write=True) as db:
        answer(db, "s1", "p1", instant(28), "correct")
    before = student.get(API + "personal", params=QUERY).json()
    monkeypatch.setattr(advice.settings, "chat", lambda db: Captured(invalid))
    result = student.post(API + "personal/advice", json=QUERY)
    assert result.status_code == 200 and result.json() == {"status": "UNAVAILABLE", "text": None}
    assert student.get(API + "personal", params=QUERY).json() == before


def test_revoke_while_waiting_rechecks_teacher_before_returning_advice(room, monkeypatch):
    store, enter = room
    teacher = enter("teacher")
    with store.transaction(write=True) as db:
        for n in range(1, 6):
            answer(db, f"s{n}", "p1", instant(26), "correct")

    def revoke():
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM course_members WHERE learner_id='teacher'")

    stub = Captured('{"text":"建议安排讨论活动。"}', revoke)
    monkeypatch.setattr(advice.settings, "chat", lambda db: stub)
    result = teacher.post(API + "classroom/advice", json=QUERY)
    assert result.status_code == 403 and "建议安排" not in result.text


def test_rendered_pdf_raw_data_excluded_and_permission_rechecked_after_render(room, monkeypatch):
    store, enter = room
    student = enter("s1")
    empty = student.get(API + "personal.pdf", params=QUERY)
    assert "暂无数据" in PdfReader(BytesIO(empty.content)).pages[0].extract_text()
    with store.transaction(write=True) as db:
        answer(db, "s1", "p1", instant(26), "correct")
        mistake(db, "s1", "公式记错", instant(28))
    result = student.get(API + "personal.pdf", params=QUERY)
    assert result.status_code == 200 and result.headers["Content-Type"] == "application/pdf"
    assert "no-store" in result.headers["Cache-Control"]
    assert result.headers["Content-Disposition"].startswith("attachment;")
    text = PdfReader(BytesIO(result.content)).pages[0].extract_text()
    assert all(part in text for part in ("个人学情报告", "公式记错", "20%", "进程调度", "复习完成率"))
    assert "不可披露" not in text

    def delayed(report):
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM course_members WHERE learner_id='s1'")
        return b"must not be released"

    monkeypatch.setattr(pdf, "render_personal", delayed)
    result = student.get(API + "personal.pdf", params=QUERY)
    assert result.status_code == 403 and b"released" not in result.content


def test_paging_and_wrapped_labels_preserve_all_rows(room):
    store, _ = room
    with store.transaction(write=True) as db:
        answer(db, "s1", "p1", END, "incorrect")
        report = personal(db, "s1", "alpha", PERIOD)
    report["points"] = [
        {
            "name": f"POINT{i:03d}" + ("长标题" * 30 if i % 3 == 0 else ""),
            "mastery": 0.25,
            "mastered": False,
        }
        for i in range(55)
    ]
    result = PdfReader(BytesIO(pdf.render_personal(report)))
    assert len(result.pages) > 2
    text = "".join(p.extract_text() for p in result.pages)
    assert all(text.count(f"POINT{i:03d}") == 1 for i in range(55))
    assert "无到期任务" in text and "统计口径" in text


def test_qualitative_suggestions_keep_fixed_phrases():
    suggestion = "建议逐一复核作答，再进一步归纳思路。"
    assert (
        advice._request(Captured(json.dumps({"text": suggestion})), {"正确率": 0.8}, False) == suggestion
    )
