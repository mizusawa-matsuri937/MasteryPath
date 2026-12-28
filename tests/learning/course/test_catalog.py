from copy import deepcopy

import pytest

from server.context import Session, session_hash
from server.versions import upload
from tests.learning.course.test_catalog_lab import BASE, OTHER, POINT, course_app, first_point, structure

URL = BASE + "/catalog"
PREVIEW = URL + "/preview"


@pytest.fixture
def lab(tmp_path):
    with course_app(tmp_path) as course:
        yield course


def test_maintainer_only_for_this_class_and_latest_revision(lab):
    assert lab.client.get(URL).json() == {"revision": 0, "chapters": []}
    lab.as_user("assistant")
    saved = lab.seed()
    assert saved["revision"] == 1 and first_point(saved)["active"]
    assert lab.client.put(URL, json=structure()).status_code == 409
    assert lab.client.put(OTHER + "/catalog", json=structure()).status_code == 403
    assert lab.client.get(OTHER + "/catalog").json()["chapters"] == []
    student = lab.as_user("student")
    assert student.get(URL).json() == saved
    assert student.put(URL, json=saved).status_code == 403
    assert student.post(PREVIEW, json={"text": "新章/新节/新点"}).status_code == 403
    assert lab.as_user("admin").get(URL).status_code == 403
    assert lab.as_user("second").get(URL).status_code == 403
    with lab.store.transaction() as db:
        assert (
            db.execute("SELECT COUNT(*) FROM audit_events WHERE action='CATALOG_SAVE'").fetchone()[0]
            == 1
        )


def test_rename_reorder_move_and_empty_sections_preserve_identity(lab):
    saved = lab.seed(POINT, {"name": "上下文切换", "type": "流程"})
    original = saved["chapters"][0]
    original["title"] = "核心机制"
    moved = original["sections"][0]["points"].pop()
    moved["name"] = "进程切换"
    saved["chapters"].insert(0, {"title": "调度", "sections": [{"title": "切换", "points": [moved]}]})
    saved["chapters"].append({"title": "空章"})
    result = lab.client.put(URL, json=saved).json()
    assert result["revision"] == 2 and first_point(result) == moved
    assert result["chapters"][1] == original
    assert result["chapters"][2]["sections"] == []
    section = result["chapters"][0]["sections"].pop()
    result["chapters"][1]["sections"].append(section)
    del result["chapters"][0]
    final = lab.client.put(URL, json=result).json()
    assert final["chapters"][0]["sections"][1] == section
    with lab.store.transaction() as db:
        assert [r[0] for r in db.execute("SELECT title FROM modules ORDER BY ordinal")] == [
            "进程",
            "切换",
        ]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_moved_foreign_ids_repeated_ids_progress_and_omissions_are_rejected(lab):
    current = lab.seed()
    lab.as_user("second")
    other = lab.seed(base=OTHER)
    lab.as_user("teacher")
    for key in ("chapters", "sections", "points"):
        edit, foreign = deepcopy(current), deepcopy(other)
        target, source = edit, foreign
        for level in ("chapters", "sections", "points"):
            if key == level:
                break
            target, source = target[level][0], source[level][0]
        own = target[key][0]
        target[key].append(own)
        assert lab.client.put(URL, json=edit).status_code == 422
        target[key] = source[key]
        assert lab.client.put(URL, json=edit).status_code == 403
    for edit in ({"mastery": 1.0}, {"roundId": "fake"}, {"id": None}, {"active": "no"}):
        invalid = deepcopy(current)
        first_point(invalid).update(edit)
        assert lab.client.put(URL, json=invalid).status_code == 422
    assert lab.client.put(URL, json={"revision": 1, "chapters": []}).status_code == 422
    assert lab.client.get(URL).json() == current


def test_outline_merges_without_writing_and_can_be_revised(lab):
    original = lab.seed()
    response = lab.client.post(
        PREVIEW,
        json={
            "text": "操作系统/进程/进程调度\n操作系统\t进程\t上下文切换\t流程\n# 存储\n## 分页\n- 页表\n### 地址转换【设计】"
        },
    )
    assert response.status_code == 200
    draft = response.json()
    assert draft["revision"] == 1 and first_point(draft) == first_point(original)
    assert len(draft["chapters"][0]["sections"][0]["points"]) == 2
    points = draft["chapters"][1]["sections"][0]["points"]
    assert [point["type"] for point in points] == ["概念", "设计"]
    assert lab.client.get(URL).json() == original
    points[0]["name"] = "多级页表"
    response = lab.client.put(URL, json=draft)
    assert response.status_code == 200
    result = response.json()["chapters"][1]["sections"][0]["points"]
    assert result[0]["name"] == "多级页表" and all(p["id"] for p in result)
    assert lab.client.put(URL, json=draft).status_code == 409


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"text": "没有层级的正文"},
        {"text": "章/节/"},
        {"text": "章/节/名称/无效类型"},
        {"text": "章/节/点", "versionId": "another"},
        {"text": "章/节/" + "长" * 121},
    ],
)
def test_outline_rejects_invalid_inputs(lab, data):
    assert lab.client.post(PREVIEW, json=data).status_code == 422
    assert lab.client.get(URL).json()["revision"] == 0


def test_outline_requires_active_version_in_this_course(lab):
    with lab.store.transaction(write=True) as db:
        db.execute(
            "INSERT INTO libraries VALUES ('book','teacher','教材',1),('private','teacher','私有',1)"
        )
        db.execute("INSERT INTO course_libraries VALUES ('c1','book')")
        db.execute("INSERT INTO scope_libraries VALUES ('c1','book',1)")
    session = Session(lab.client.app.state.services, session_hash(lab.sessions["teacher"]))
    text = "第一章 调度\n1.1 进程\n1.1.1 进程调度\n这里是正文。".encode()
    old = upload(session, "book", None, "outline.md", text, False)
    private = upload(session, "private", None, "outline.md", text, False)
    new = upload(session, "book", old["documentId"], "outline.md", text, False)
    assert new["status"] == "READY"
    assert lab.client.post(PREVIEW, json={"versionId": private["versionId"]}).status_code == 403
    assert lab.client.post(PREVIEW, json={"versionId": old["versionId"]}).status_code == 410
    draft = lab.client.post(PREVIEW, json={"versionId": new["versionId"]}).json()
    assert first_point(draft)["name"] == "进程调度"
    assert lab.client.get(URL).json()["revision"] == 0


def test_pdf_uses_current_extracted_text_without_model_or_new_ocr(lab):
    from tools.make_handouts import make_pdf

    with lab.store.transaction(write=True) as db:
        db.execute("INSERT INTO libraries VALUES ('slides','teacher','课件',1)")
        db.execute("INSERT INTO course_libraries VALUES ('c1','slides')")
        db.execute("INSERT INTO scope_libraries VALUES ('c1','slides',1)")
    session = Session(lab.client.app.state.services, session_hash(lab.sessions["teacher"]))
    data = make_pdf(2, "OS/Processes/Scheduling")
    source = upload(session, "slides", None, "slides.pdf", data, False)
    assert source["status"] == "READY"
    draft = lab.client.post(PREVIEW, json={"versionId": source["versionId"]})
    assert draft.status_code == 200 and first_point(draft.json())["name"] == "Scheduling"
    assert lab.client.get(URL).json()["chapters"] == []


@pytest.mark.parametrize(
    "text",
    [
        "\n".join(f"# 章{i}" for i in range(201)),
        "# 章\n" + "\n".join(f"## 节{i}" for i in range(1001)),
        "# 章\n## 节\n" + "\n".join(f"- 点{i}" for i in range(501)),
    ],
)
def test_preview_enforces_limits_before_writing(lab, text):
    response = lab.client.post(PREVIEW, json={"text": text})
    assert response.status_code == 422 and response.json()["code"] == "CATALOG_TOO_LARGE"
    assert lab.client.get(URL).json() == {"revision": 0, "chapters": []}
