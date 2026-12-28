"""Whole application replay of T-CLASS and T-HW. Only the UTC clock is controlled."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from tools.classroom import (
    API,
    TITLE,
    TOPIC,
    ClassGroup,
    classroom,
    create_course,
    get,
    join,
    publish,
    receive,
    request,
)

from .test_personal import EVENING, Clock, build_path, due, same_time, self_card, submit

BEFORE = EVENING - timedelta(hours=1)
ORIGINAL = EVENING + timedelta(hours=1)
EXTEND_AT = ORIGINAL - timedelta(minutes=10)
EXTENDED = ORIGINAL + timedelta(days=1)
RESTRICTED = ("FCFS", "First Come, First Served", "首字母组成", "correctAnswer", "explanation")


@pytest.fixture
def teaching(tmp_path, monkeypatch):
    for name in ("MP_LLM_BASE_URL", "MP_EMBED_BASE_URL", "MP_LLM_MODEL", "MP_LLM_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    db = tmp_path / "teaching.sqlite3"
    clock = Clock(BEFORE)
    with classroom(db, clock=clock) as group:
        yield db, group, clock


def payload_without_answers(data):
    content = json.dumps(data, ensure_ascii=False)
    assert not any(value in content for value in RESTRICTED), "受限反馈出现答案或解析"
    return data


def path_for(group, resource):
    return f"/courses/{group.scope}/{resource}"


def homework(group: ClassGroup, *, hint=None, kind="SHORT"):
    return publish(group.teacher, group.scope, [group.versions[kind]], EVENING, ORIGINAL, hint=hint)


def test_two_students_concurrent_delivery_and_independent_chronology(teaching):
    db, group, clock = teaching
    leader, second = group.students
    draft = homework(group)
    assert draft["hintMode"] is True
    key, version = draft["id"], group.versions["SHORT"]
    assert get(second, f"/assignments/{key}")["cards"] == []
    clock.time = EVENING
    # Two clients reopening a homework card must converge. This action isn't explicit practice.
    gate = Barrier(6)

    def visit(_number):
        gate.wait(10)
        return receive(leader, key, version)["card"]

    with ThreadPoolExecutor(max_workers=6) as executor:
        cards = list(executor.map(visit, range(6)))
    assert len({item["attemptId"] for item in cards}) == 1
    first = cards[0]
    assert first["scopeId"] == group.scope and first["assignmentId"] == key
    assert first["pointId"] == group.point_id and first["source"] == "ASSIGNMENT"
    first_id = first["attemptId"]
    other = receive(second, key, version)["card"]
    assert other["cardVersion"] == first["cardVersion"] == version
    assert other["attemptId"] != first_id
    denied = request(second, "GET", "/attempts/" + first_id, 403)
    assert denied["code"] == "ACCESS_DENIED"
    payload_without_answers(denied)
    wrong = payload_without_answers(submit(leader, first_id, "RR"))
    assert wrong["result"] == "incorrect" and wrong["mastery"] == 0
    same_time(wrong["dueAt"], EVENING + timedelta(minutes=10))
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT count(*) FROM progress WHERE point_id=?", (group.point_id,)
        ).fetchone() == (1,)
    assert due(second) == []
    right = submit(second, other["attemptId"], "FCFS")
    assert right["result"] == "correct" and right["mastery"] == 0.2
    same_time(right["dueAt"], EVENING + timedelta(days=1))
    assert not {"correctAnswer", "explanation"}.intersection(right)
    for client, mastery in [(leader, 0), (second, 0.2)]:
        point = get(client, path_for(group, "catalog"))["chapters"][0]["sections"][0]["points"][0]
        assert point["id"] == group.point_id and point["mastery"] == mastery
    clock.time = EVENING + timedelta(minutes=9, seconds=59, milliseconds=999)
    assert due(leader) == due(second) == []
    clock.time += timedelta(milliseconds=1)
    assert not due(second)
    [review] = due(leader)
    assert review["scopeKind"] == "COURSE" and review["scopeName"] == TITLE
    repeat = request(leader, "POST", f"/reviews/{review['roundId']}/practice", 201)
    assert repeat["assignmentId"] == key and repeat["attemptId"] != first_id
    assert repeat["parentAttemptId"] == first_id
    payload_without_answers(submit(leader, repeat["attemptId"], "Not sure"))
    assert submit(leader, first_id, "RR") == wrong
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT count(*) FROM answers").fetchone() == (3,)
        assert conn.execute("SELECT count(*) FROM progress").fetchone() == (2,)
        assert conn.execute("SELECT count(*) FROM review_rounds").fetchone() == (3,)
        assert conn.execute(
            "SELECT count(*) FROM review_rounds WHERE status='SCHEDULED'"
        ).fetchone() == (2,)


def test_extend_one_of_two_assignments_revisit_and_retry_recheck_latest_authority(teaching):
    db, group, clock = teaching
    student = group.students[0]
    version = group.versions["SHORT"]
    limited, normal = homework(group), homework(group, hint=False)
    first, other = limited["id"], normal["id"]
    assert first != other
    url = "/assignments/" + first
    clock.time = EVENING
    old = receive(student, first, version)
    new = receive(student, other, version)
    original_id, alternate_id = (item["card"]["attemptId"] for item in (old, new))
    assert original_id != alternate_id
    for item in (old, new, get(student, "/assignments/" + other)):
        payload_without_answers(item)
    wrong = payload_without_answers(submit(student, original_id, "RR"))
    assert wrong["direction"] and wrong["result"] == "incorrect"
    ordinary = submit(student, alternate_id, "RR")
    assert ordinary["correctAnswer"] == "FCFS" and ordinary["explanation"]
    clock.time = EXTEND_AT
    change = {"deadline": EXTENDED.isoformat()}
    for refused in (student, group.administrator, group.assistant):
        assert request(refused, "POST", url + "/extend", 403, json=change)["code"] == "ACCESS_DENIED"
    # Force storage failure in the same transaction as the extension.
    with sqlite3.connect(db) as connection:
        connection.execute("""CREATE TRIGGER interrupt_extension AFTER UPDATE OF deadline ON assignments
                           BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
    assert (
        request(group.teacher, "POST", url + "/extend", 503, json=change)["code"]
        == "STORAGE_UNAVAILABLE"
    )
    unaffected = get(student, url)
    same_time(unaffected["deadline"], ORIGINAL)
    assert unaffected["extensions"] == []
    with sqlite3.connect(db) as connection:
        connection.execute("DROP TRIGGER interrupt_extension")
    request(group.teacher, "POST", url + "/extend", json=change)
    clock.time = ORIGINAL
    info = get(student, url)
    payload_without_answers(info)
    assert info["status"] == "OPEN" and info["canSubmit"]
    [transition] = info["extensions"]
    same_time(transition["previousDeadline"], ORIGINAL)
    same_time(transition["changedAt"], EXTEND_AT)
    same_time(transition["deadline"], EXTENDED)
    assert submit(student, original_id, "RR") == wrong
    payload_without_answers(receive(student, first, version))
    payload_without_answers(get(student, f"/attempts/{original_id}"))
    cross = get(student, "/assignments/" + other)
    assert cross["status"] == "CLOSED" and not cross["canSubmit"]
    assert get(student, f"/attempts/{alternate_id}")["feedback"]["correctAnswer"] == "FCFS"
    # A separate personal scope containing an identically named point is unaffected.
    scope, point = build_path(student, name=TOPIC)
    own = self_card(student, scope, point)
    assert submit(student, own, "RR")["correctAnswer"] == "Round Robin"
    pending = request(student, "POST", f"/attempts/{original_id}/retry", 201)
    assert pending["assignmentId"] == first and pending["cardVersion"] == version
    clock.time = EXTENDED - timedelta(milliseconds=1)
    payload_without_answers(get(student, url))
    payload_without_answers(submit(student, original_id, "RR"))
    clock.time = EXTENDED
    archived = get(student, url)
    assert archived["status"] == "CLOSED" and not archived["canSubmit"]
    assert archived["cards"][0]["canExplain"]
    replay = submit(student, original_id, "RR")
    assert replay["correctAnswer"] == "FCFS"
    assert replay["savedAt"] == wrong["savedAt"] and replay["mastery"] == wrong["mastery"]
    assert submit(student, pending["attemptId"], "RR", 409)["code"] == "SUBMISSION_CLOSED"
    assert request(student, "POST", f"/attempts/{original_id}/retry", 409)["code"] == "SUBMISSION_CLOSED"
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT count(*) FROM answers").fetchone() == (3,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_grant_revocation_between_workbook_preview_and_confirm(teaching):
    from tools.classroom import TEMPLATE, XLSX, preview_bank

    _, group, _ = teaching
    other = create_course(group.teacher, "系统结构")
    draft = preview_bank(group.assistant, group.scope, TEMPLATE.read_bytes())
    assert draft["valid"] and draft["previewId"]
    current = get(group.teacher, path_for(group, "bank"))["items"]
    assert len(current) == 3
    for learner in (group.assistant, group.students[0], group.administrator):
        result = request(
            learner,
            "POST",
            f"/courses/{other['id']}/bank/preview",
            403,
            files={"file": ("try.xlsx", TEMPLATE.read_bytes(), XLSX)},
        )
        assert result["code"] == "ACCESS_DENIED"
        payload_without_answers(result)
    request(
        group.teacher,
        "POST",
        path_for(group, "assistants"),
        json={"username": group.accounts["assistant"].username, "grant": False},
    )
    failed = request(
        group.assistant,
        "POST",
        path_for(group, "bank/confirm"),
        403,
        json={"previewId": draft["previewId"]},
    )
    assert failed["code"] == "ACCESS_DENIED"
    assert get(group.teacher, path_for(group, "bank"))["items"] == current
    join(group.assistant, other)
    join(group.assistant, other)
    assert get(group.assistant, f"/courses/{other['id']}")["role"] == "STUDENT"
    assert get(group.teacher, f"/courses/{other['id']}")["studentCount"] == 1
    request(group.assistant, "GET", f"/courses/{other['id']}/bank", 403)
    request(group.assistant, "GET", path_for(group, "bank"), 403)


def test_restricted_provenance_cannot_be_removed_or_attached_to_another_scope(teaching):
    from .test_teaching_flow import as_events

    _, group, clock = teaching
    student = group.students[0]
    key = homework(group)["id"]
    clock.time = EVENING
    issued = receive(student, key, group.versions["SHORT"])["card"]
    attempt = issued["attemptId"]
    payload_without_answers(submit(student, attempt, "RR"))
    personal, point = build_path(student, TOPIC)
    bound = {"scopeId": group.scope, "pointId": group.point_id}
    question = {"question": "这道题应该先看什么条件？"}
    for linkage in ({"assignmentId": key, "attemptId": attempt}, {"attemptId": attempt}):
        stream = as_events(student.post(API + "/tutor/ask", json={**bound, **question, **linkage}))
        assert stream[0][0] == "start" and stream[-1][0] == "done"
        assert all(kind not in ("citation", "card") for kind, data in stream)
        assert any(kind == "delta" and data["text"].strip() for kind, data in stream)
        payload_without_answers(stream)
    history = get(student, f"/tutor/history?scopeId={group.scope}&pointId={group.point_id}")
    payload_without_answers(history)
    assert len(history["items"]) == 2
    denied = request(
        student,
        "POST",
        "/tutor/ask",
        403,
        json={**question, "scopeId": personal, "pointId": point, "attemptId": attempt},
    )
    assert denied["code"] == "ACCESS_DENIED"
    guest = group.students[1]
    request(guest, "POST", "/coach/runs", 403, json={**bound, "assignmentId": key, "attemptId": attempt})
    assert get(guest, f"/tutor/history?scopeId={group.scope}&pointId={group.point_id}")["items"] == []


def test_pending_invite_role_change_disable_restore_and_old_attempt_revocation(teaching):
    from fastapi.testclient import TestClient

    from server.main import create_app
    from tools.classroom import login

    db, group, clock = teaching
    account = group.accounts["student1"]
    student = group.students[0]
    assignment = homework(group)["id"]
    clock.time = EVENING
    active = receive(student, assignment, group.versions["SHORT"])["card"]
    attempt = active["attemptId"]
    saved = submit(student, attempt, "RR")
    course = create_course(group.teacher, "计算机组成")
    old = {"code": course["inviteCode"]}
    assert not request(student, "POST", "/courses/preview", json=old)["joined"]
    fresh = request(
        group.teacher,
        "POST",
        f"/courses/{course['id']}/invite",
        json={"inviteExpiresAt": ORIGINAL.isoformat()},
    )
    assert fresh["inviteCode"] != old["code"]
    stale = request(student, "POST", "/courses/join", 409, json={**old, "courseId": course["id"]})
    assert stale["code"] == "INVALID_INVITE"
    request(student, "GET", f"/courses/{course['id']}", 403)
    join(student, fresh)
    state = get(student, "/auth/me")
    staff = "/admin/accounts/" + state["account"]["id"]
    for grant, role in [(True, "ASSISTANT"), (False, "STUDENT")]:
        request(
            group.teacher,
            "POST",
            f"/courses/{course['id']}/assistants",
            json={"username": account.username, "grant": grant},
        )
        assert get(student, f"/courses/{course['id']}")["role"] == role
        assert get(student, "/courses/" + group.scope)["role"] == "STUDENT"
        assert submit(student, attempt, "RR") == saved
        request(student, "GET", path_for(group, "bank"), 403)
    request(
        group.administrator, "POST", staff + "/status", json={"disabled": True, "reason": "测试禁用"}
    )
    for method, path, payload in (
        ("GET", "/attempts/" + attempt, {}),
        ("POST", "/attempts/submit", {"json": {"attemptId": attempt, "answer": "RR"}}),
        ("GET", "/reviews", {}),
        ("GET", "/courses", {}),
        ("GET", "/paths", {}),
    ):
        response = request(student, method, path, 403, **payload)
        assert response["code"] == "ACCOUNT_DISABLED"
    clock.time += timedelta(minutes=16)
    with TestClient(create_app(db, clock=clock)) as clean:
        get(clean, "/session")
        request(clean, "POST", "/auth/login", 403, json=account.login())
        request(
            group.administrator,
            "POST",
            staff + "/status",
            json={"disabled": False, "reason": "测试恢复"},
        )
        request(student, "GET", "/attempts/" + attempt, 401)
        logged = login(clean, account)
        assert logged["learnerId"] == state["learnerId"]
        assert submit(clean, attempt, "RR") == saved
        assert len(due(clean)) == 1
        request(clean, "POST", path_for(group, "leave"), 204, json={"confirm": True})
        assert due(clean) == []
        request(clean, "GET", "/attempts/" + attempt, 403)
        request(clean, "GET", "/assignments/" + assignment, 403)
        assert submit(clean, attempt, "RR", 403)["code"] == "ACCESS_DENIED"
    audit = get(group.administrator, "/admin/audit")["items"]
    assert sum(1 for event in audit if event["target"] == state["account"]["id"]) >= 3
    assert not any(
        forbidden in json.dumps(audit, ensure_ascii=False)
        for forbidden in ("password", "teaching-demo.pdf", "token_hash", account.password)
    )


def test_closed_work_retains_original_grade_when_its_later_review_is_due(teaching):
    db, group, clock = teaching
    task = homework(group)
    student = group.students[0]
    clock.time = EVENING
    version = group.versions["SHORT"]
    uri = "/assignments/" + task["id"]
    first = receive(student, task["id"], version)["card"]["attemptId"]
    passed = submit(student, first, "FCFS")
    assert passed["result"] == "correct"
    clock.time = ORIGINAL
    snapshot = get(student, uri)
    assert snapshot["answeredCount"] == 1 and snapshot["status"] == "CLOSED"
    assert snapshot["cards"][0]["feedback"]["correctAnswer"] == "FCFS"
    assert due(student) == []
    assert request(student, "POST", f"/attempts/{first}/retry", 409)["code"] == "SUBMISSION_CLOSED"
    assert (
        request(student, "POST", uri + "/attempts", 409, json={"cardVersion": version})["code"]
        == "SUBMISSION_CLOSED"
    )
    clock.time = EVENING + timedelta(days=1)
    [round_] = due(student)
    practice = request(student, "POST", f"/reviews/{round_['roundId']}/practice", 201)
    assert practice["source"] == "REVIEW" and practice["assignmentId"] == task["id"]
    assert practice["attemptId"] != first and practice["parentAttemptId"] == first
    saved = submit(student, practice["attemptId"], "RR")
    assert saved["result"] == "incorrect" and saved["mastery"] == 0.1
    assert submit(student, practice["attemptId"], "RR") == saved
    assert due(student) == []
    final = get(student, uri)
    assert final["answeredCount"] == 1 and final["cards"] == snapshot["cards"]
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT source,count(*) FROM attempts GROUP BY source ORDER BY source"
        ).fetchall() == [("ASSIGNMENT", 1), ("REVIEW", 1)]
        assert conn.execute("SELECT count(*) FROM answers").fetchone() == (2,)


def test_course_sources_and_previous_replies_recheck_extension_and_membership(teaching):
    from .test_space import upload
    from .test_teaching_flow import as_events

    _, group, clock = teaching
    student, second = group.students
    lib = request(group.teacher, "POST", path_for(group, "libraries"), 201, json={"name": "授课资料"})[
        "id"
    ]
    assert lib not in {row["id"] for row in get(group.teacher, "/libraries")["items"]}
    assert get(student, path_for(group, "libraries"))["items"][0]["id"] == lib
    secret = "scheduler 考点复盘，先来先服务的英文缩写为 FCFS。"
    shared = "互斥指的是资源在同一时刻只能由一个进程占用。"
    upload(group.teacher, lib, "ordinary.txt", shared.encode(), "text/plain")
    initial = upload(group.teacher, lib, "intro.txt", secret.encode(), "text/plain")
    uri = f"/versions/{initial['versionId']}"
    assert student.get(API + uri + "/original").content == secret.encode()
    [chunk] = get(student, uri + "/chunks")["items"]
    stream = as_events(
        student.post(
            API + "/tutor/ask",
            json={
                "scopeId": group.scope,
                "pointId": group.point_id,
                "question": "scheduler 是什么？",
            },
        )
    )
    assert stream[-1][1]["status"] == "DEGRADED"
    citation = next(
        item["citationId"]
        for name, item in stream
        if name == "citation" and item["versionId"] == initial["versionId"]
    )
    citation_url = "/tutor/citations/" + citation
    assert "FCFS" in get(student, citation_url)["text"]
    request(second, "GET", citation_url, 410)
    replacement = upload(
        group.teacher,
        lib,
        "intro.txt",
        ("更新：" + secret).encode(),
        "text/plain",
        initial["documentId"],
    )
    assert get(student, citation_url)["historical"]
    first = homework(group)
    clock.time = EXTEND_AT
    request(
        group.teacher,
        "POST",
        f"/assignments/{first['id']}/extend",
        json={"deadline": EXTENDED.isoformat()},
    )
    clock.time = ORIGINAL

    def search(query):
        return request(student, "POST", path_for(group, "search"), json={"query": query})

    paths = (
        uri + "/original",
        uri + "/chunks",
        uri + "/chunks/" + chunk["chunkId"],
        f"/versions/{replacement['versionId']}/original",
    )
    for path in paths:
        assert request(student, "GET", path, 403)["code"] == "ANSWER_RESTRICTED"
    assert request(student, "GET", citation_url, 410)["code"] == "SOURCE_UNAVAILABLE"
    history = get(student, f"/tutor/history?scopeId={group.scope}&pointId={group.point_id}")
    payload_without_answers(history)
    [entry] = history["items"]
    assert entry["citations"] == []
    assert entry["method"] == "NONE" and entry["retrieval"] == "UNAVAILABLE"
    assert entry["notice"] == "当前作业只可查看解题方向。"
    assert entry["text"] == get(student, "/assignments/" + first["id"])["cards"][0]["direction"]
    assert entry["text"] and secret not in entry["text"] and "scheduler" not in entry["text"]
    assert any(shared in h["text"] for h in search("互斥")["hits"])
    payload_without_answers(search("scheduler"))
    assert group.teacher.get(API + uri + "/original").content == secret.encode()
    for client in (group.assistant, second):
        request(
            client,
            "POST",
            f"/libraries/{lib}/documents",
            403,
            files={"file": ("new.txt", b"Synthetic class notes", "text/plain")},
        )
    clock.time = EXTENDED
    assert get(student, citation_url)["historical"]
    assert student.get(API + uri + "/original").content == secret.encode()
    assert search("scheduler")["hits"][0]["versionId"] == replacement["versionId"]
    request(student, "POST", path_for(group, "leave"), 204, json={"confirm": True})
    for path in paths:
        assert request(student, "GET", path, 403)["code"] == "ACCESS_DENIED"
    request(student, "GET", citation_url, 410)
    request(student, "GET", f"/tutor/history?scopeId={group.scope}", 403)
