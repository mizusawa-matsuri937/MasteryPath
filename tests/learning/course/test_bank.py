import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from learning.course import assignments, bank
from learning.course.bank_excel import TEMPLATE
from server.context import ApiError, timestamp
from tests.learning.course.test_bank_excel import workbook
from tests.learning.course.test_catalog_lab import BASE, OTHER, POINT, course_app, first_point

URL = BASE + "/bank"
PREVIEW = URL + "/preview"
CONFIRM = URL + "/confirm"
SHORT = {"kind": "SHORT", "stem": "先来先服务调度的英文缩写？", "correctAnswer": "FCFS"}


@pytest.fixture
def lab(tmp_path):
    with course_app(tmp_path, bank.router, assignments.router) as course:
        yield course


def preview(lab, file=None, path=PREVIEW):
    content = TEMPLATE.read_bytes() if file is None else file
    return lab.client.post(path, files={"file": ("questions.xlsx", content)})


def publish(lab, version):
    return lab.client.post(
        BASE + "/assignments",
        json={
            "title": "作业",
            "startsAt": timestamp(lab.now),
            "deadline": timestamp(lab.now + 60_000),
            "cardVersions": [version],
        },
    )


def test_template_and_confirmed_batch_are_scoped_and_immutable(lab):
    point = first_point(lab.seed())
    response = lab.as_user("assistant").get(URL + "/template")
    assert response.status_code == 200 and response.content == TEMPLATE.read_bytes()
    assert "no-store" in response.headers["Cache-Control"]
    draft = preview(lab).json()
    assert draft["valid"] and draft["errors"] == []
    assert [item["row"] for item in draft["items"]] == [2, 3, 4]
    assert lab.client.get(URL).json() == {"items": []}
    assert lab.client.post(CONFIRM, json=draft).status_code == 422
    result = lab.client.post(CONFIRM, json={"previewId": draft["previewId"]})
    assert result.status_code == 201
    items = result.json()["items"]
    assert [q["kind"] for q in items] == ["SINGLE", "SHORT", "OPEN"]
    assert all(q["active"] and q["pointId"] == point["id"] for q in items)
    assert items[0]["options"][1] == {"label": "B", "text": "就绪"}
    assert items[0]["correctAnswer"] == "B"
    assert lab.client.get(URL).json()["items"] == items
    assert lab.client.post(CONFIRM, json={"previewId": draft["previewId"]}).status_code == 409
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM bank_previews").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM card_versions WHERE origin='TEACHER'").fetchone()[0] == 3
        event = db.execute("SELECT * FROM audit_events WHERE action='BANK_IMPORT'").fetchone()
        assert event["actor_id"] == "assistant" and json.loads(event["after_json"]) == {"count": 3}
        assert "FCFS" not in str(dict(event))
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("name", ["student", "admin", "second"])
def test_student_admin_and_other_teacher_have_no_bank_access(lab, name):
    point = first_point(lab.seed())["id"]
    question = {**SHORT, "pointId": point}
    version = lab.client.post(URL, json=question).json()["cardVersion"]
    owner_preview = preview(lab).json()["previewId"]
    client = lab.as_user(name)
    for result in (
        client.get(URL),
        client.get(URL + "/template"),
        client.put(URL + "/" + version, json=question),
        client.post(URL, json=question),
        preview(lab, b"invalid"),
        client.post(CONFIRM, json={"previewId": owner_preview}),
    ):
        assert result.status_code == 403
        assert "FCFS" not in result.text and version not in result.text


def test_identity_course_recheck_and_mid_upload_revocation(lab, monkeypatch):
    lab.seed()
    client = lab.as_user("assistant")
    assert preview(lab, path=OTHER + "/bank/preview").status_code == 403
    confirm = {"previewId": preview(lab).json()["previewId"]}
    assert lab.as_user("teacher").post(CONFIRM, json=confirm).status_code == 403
    assert lab.as_user("second").post(OTHER + "/bank/confirm", json=confirm).status_code == 403
    original = bank.read_rows

    def revoke_when_parsing(*args):
        result = original(*args)
        with lab.store.transaction(write=True) as db:
            db.execute("UPDATE course_members SET role='STUDENT' WHERE learner_id='assistant'")
        return result

    monkeypatch.setattr(bank, "read_rows", revoke_when_parsing)
    lab.as_user("assistant")
    assert preview(lab).status_code == 403
    assert client.post(CONFIRM, json=confirm).status_code == 403
    assert lab.as_user("teacher").get(URL).json() == {"items": []}


def test_stale_expired_and_disabled_previews_cannot_insert(lab):
    saved = lab.seed()
    confirm = {"previewId": preview(lab).json()["previewId"]}
    first_point(saved)["name"] = "新名称"
    assert lab.client.put(BASE + "/catalog", json=saved).status_code == 200
    assert lab.client.post(CONFIRM, json=confirm).json()["code"] == "REVISION_CONFLICT"
    batch = workbook(["新名称", "开放题", "建议？"])
    latest = {"previewId": preview(lab, batch).json()["previewId"]}
    lab.now += bank.PREVIEW_TTL
    assert lab.client.post(CONFIRM, json=latest).json()["code"] == "PREVIEW_EXPIRED"
    latest = {"previewId": preview(lab, batch).json()["previewId"]}
    with lab.store.transaction(write=True) as db:
        db.execute("UPDATE accounts SET disabled=1 WHERE learner_id='teacher'")
    assert lab.client.post(CONFIRM, json=latest).status_code == 403
    assert lab.as_user("assistant").get(URL).json() == {"items": []}


def test_errors_use_physical_rows_and_write_nothing(lab):
    lab.seed()
    data = workbook(
        ["进程调度", "简答题", "正确行", None, None, None, None, "答案"],
        [],
        ["未在本课", "简答题", "另一个点"],
        ["进程调度", "未知类型", "题型"],
        ["进程调度", "简答题", " "],
        ["进程调度", "简答题", "缺答案"],
        ["进程调度", "单选题", "单个选项", "甲", None, None, None, "A"],
        ["进程调度", "单选题", "不连续", "甲", None, "丙", None, "A"],
        ["进程调度", "单选题", "重复", "甲", "甲", None, None, "甲"],
        ["进程调度", "单选题", "答案未出现在选项", "甲", "乙", None, None, "C"],
        ["进程调度", "开放题", "多余选项", "甲"],
        ["进程调度", "简答题", "=1+1"],
    )
    draft = preview(lab, data).json()
    assert draft == {"valid": False, "previewId": None, "items": [], "errors": draft["errors"]}
    assert [item["row"] for item in draft["errors"]] == list(range(4, 14))
    assert all(item["message"] for item in draft["errors"])
    with lab.store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM bank_previews").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM card_versions").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM bank_versions").fetchone()[0] == 0


def test_ambiguous_points_require_ids_and_disabled_points_do_not_match(lab):
    saved = lab.seed(POINT, POINT)
    repeated = preview(lab).json()
    assert not repeated["valid"] and "同名" in repeated["errors"][0]["message"]
    point = first_point(saved)
    batch = workbook(
        [point["id"], "单选题", "请选择", "正确", "错误", None, None, "正确"],
        [point["id"], "开放题", "你的意见？"],
    )
    draft = preview(lab, batch).json()
    assert draft["valid"] and draft["items"][1]["correctAnswer"] is None
    point["active"] = False
    assert lab.client.put(BASE + "/catalog", json=saved).status_code == 200
    assert not preview(lab, batch).json()["valid"]
    assert preview(lab).json()["valid"]
    assert lab.client.post(URL, json={**SHORT, "pointId": point["id"]}).status_code == 409


def test_database_failure_rolls_back_the_batch_and_retry_consumes_it_once(lab):
    lab.seed()
    data = {"previewId": preview(lab).json()["previewId"]}
    with lab.store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER reject_second BEFORE INSERT ON card_versions WHEN NEW.kind='SHORT'
                      BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END""")
    failed = lab.client.post(CONFIRM, json=data)
    assert failed.status_code == 503 and "synthetic" not in failed.text
    with lab.store.transaction(write=True) as db:
        assert db.execute("SELECT COUNT(*) FROM card_versions").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM bank_previews").fetchone()[0] == 1
        db.execute("DROP TRIGGER reject_second")
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: lab.client.post(CONFIRM, json=data).status_code, range(2)))
    assert sorted(statuses) == [201, 409]
    assert len(lab.client.get(URL).json()["items"]) == 3


def test_confirm_rechecks_stored_grading_basis(lab):
    lab.seed()
    data = {"previewId": preview(lab).json()["previewId"]}
    with lab.store.transaction(write=True) as db:
        db.execute("UPDATE bank_previews SET items=json_set(items,'$[1].correctAnswer',NULL)")
    assert lab.client.post(CONFIRM, json=data).status_code == 422
    assert not lab.client.get(URL).json()["items"]


def test_edit_keeps_published_versions_stable_and_excludes_reserved_questions(lab):
    point = first_point(lab.seed())["id"]
    question = {**SHORT, "pointId": point}
    old = lab.client.post(URL, json=question).json()["cardVersion"]
    published = publish(lab, old)
    assert published.status_code == 201
    task = "/api/v1/assignments/" + published.json()["id"]
    changed = {**question, "stem": "短作业优先的缩写？", "correctAnswer": "SJF"}
    latest = lab.as_user("assistant").put(URL + "/" + old, json=changed).json()
    assert latest["cardVersion"] != old and latest["correctAnswer"] == "SJF"
    assert lab.client.put(URL + "/" + old, json=changed).status_code == 409
    assert lab.client.get(URL).json()["items"] == [latest]
    teacher = lab.as_user("teacher")
    assert teacher.get(task).json()["cards"][0]["correctAnswer"] == "FCFS"
    assert publish(lab, old).status_code == 409
    with lab.store.transaction() as db:
        assert not bank.select_versions(db, "student", "c1", point, now=lab.now)
        assert bank.select_versions(db, "student", "c1", point, now=lab.now + 60_000) == [
            latest["cardVersion"]
        ]
        with pytest.raises(ApiError):
            bank.select_versions(db, "student", "c2", point, now=lab.now)
    with pytest.raises(sqlite3.IntegrityError), lab.store.transaction(write=True) as db:
        db.execute("UPDATE card_versions SET stem='invalid' WHERE id=?", (old,))
    assert publish(lab, latest["cardVersion"]).status_code == 201


def test_foreign_versions_points_and_invalid_manual_answers_rejected(lab):
    point = first_point(lab.seed())["id"]
    lab.as_user("second")
    other_point = first_point(lab.seed(base=OTHER))["id"]
    remote = lab.client.post(OTHER + "/bank", json={**SHORT, "pointId": other_point}).json()
    teacher = lab.as_user("teacher")
    assert teacher.post(URL, json={**SHORT, "pointId": other_point}).status_code == 403
    assert (
        teacher.put(URL + "/" + remote["cardVersion"], json={**SHORT, "pointId": point}).status_code
        == 403
    )
    assert publish(lab, remote["cardVersion"]).status_code == 403
    for bad in (
        {"kind": "OTHER"},
        {"stem": ""},
        {"correctAnswer": ""},
        {"pointId": other_point, "scopeId": "c2"},
        {"kind": "SINGLE", "options": [{"label": "A", "text": "甲"}, {"label": "B", "text": "乙"}]},
        {"direction": "字" * 1001},
        {"explanation": "字" * 4001},
        {"origin": "AI"},
    ):
        assert teacher.post(URL, json={**SHORT, "pointId": point, **bad}).status_code == 422
    assert not teacher.get(URL).json()["items"]


def test_maximum_batch_keeps_last_row_and_all_versions(lab):
    lab.seed()
    data = workbook(
        *[["进程调度", "简答题", f"合成题 {i}", None, None, None, None, "FCFS"] for i in range(1000)]
    )
    draft = preview(lab, data).json()
    assert draft["valid"] and len(draft["items"]) == 1000 and draft["items"][-1]["row"] == 1001
    saved = lab.client.post(CONFIRM, json={"previewId": draft["previewId"]})
    assert saved.status_code == 201
    items = saved.json()["items"]
    assert len({row["cardVersion"] for row in items}) == 1000 and items[-1]["stem"] == "合成题 999"
    assert lab.client.get(URL).json()["items"] == items
