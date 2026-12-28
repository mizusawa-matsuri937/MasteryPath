"""使用合成 JPEG、PNG 和受控识别器，核对超时、权限和可恢复的手工草稿。"""

import json
from io import BytesIO
from time import sleep
from types import SimpleNamespace

import pytest
from PIL import Image

from learning.mistakes import images, suggest
from learning.providers.remote import ProviderError
from tests.learning.course.test_assignments import publish

BASE = "/mistakes"


def picture(fmt="JPEG"):
    stream = BytesIO()
    Image.new("RGB", (72, 36), "white").save(stream, format=fmt)
    return stream.getvalue()


def upload(book, data, actor="one", status=200):
    r = book.request(
        actor,
        "POST",
        BASE + "/ocr",
        files={"file": ("question.jpg", data)},
        data={"scopeId": "course-a"},
    )
    assert r.status_code == status, (r.status_code, r.text[:200])
    return r.json()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_ocr_read_once_then_use_human_corrections(book, monkeypatch, fmt):
    calls = []

    def read(content, timeout):
        calls.append(timeout)
        return " OCR 示例 "

    monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=read))
    raw = picture(fmt)
    state = upload(book, raw)
    assert state["code"] == "OK" and state["text"] == "OCR 示例"
    assert len(calls) == 1 and 0 < calls[0] < 5
    url = BASE + "/images/" + state["imageId"]
    assert book.request("one", "GET", url).content == raw
    assert book.call("two", url, status=403)["code"] == "ACCESS_DENIED"
    assert book.call("teacher", url, status=403)["code"] == "ACCESS_DENIED"
    body = book.draft | {"stem": "人工更正的题干", "imageId": state["imageId"]}
    book.call("two", BASE, body, 403)
    saved = book.call("one", BASE, body, 201)
    assert saved["source"] == "PHOTO" and saved["stem"] == body["stem"]
    item = BASE + "/" + saved["mistakeId"]
    assert book.call("one", item) == saved
    assert book.call("one", BASE, body | {"clientId": "second"}, 409)["code"] == "IMAGE_USED"
    book.call("one", item, method="DELETE", status=204)
    assert book.call("one", url, status=403)["code"] == "ACCESS_DENIED"
    assert len(calls) == 1


@pytest.mark.parametrize("fault", ["late", "OCR_FAILED", "PROVIDER_TIMEOUT", "OCR_NOT_REVIEWED"])
def test_failure_does_not_overwrite_user_fields(book, monkeypatch, fault):
    def read(content, timeout):
        if fault == "late":
            sleep(0.09)
            return "迟到的识别结果"
        raise ProviderError(fault)

    monkeypatch.setattr(images, "OCR_SECONDS", 0.04)
    monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=read))
    raw = picture()
    draft = upload(book, raw)
    assert draft["code"] == ("OCR_TIMEOUT" if fault in ("late", "PROVIDER_TIMEOUT") else fault)
    assert draft["notice"] and draft["text"] == ""
    assert book.request("one", "GET", BASE + "/images/" + draft["imageId"]).content == raw
    saved = book.call("one", BASE, book.draft | {"imageId": draft["imageId"]}, 201)
    assert (saved["stem"], saved["answer"]) == (book.draft["stem"], book.draft["answer"])


def test_malformed_overlong_and_unauthorized_uploads_never_start_ocr(book, monkeypatch):
    monkeypatch.setattr(images, "create_ocr", lambda: pytest.fail("拒绝前不应请求 OCR"))
    assert upload(book, b"invalid", status=422)["code"] == "INVALID_IMAGE"
    assert upload(book, b"x" * 2_000_001, status=413)["code"] == "IMAGE_TOO_LARGE"
    upload(book, picture(), "other", 403)
    upload(book, picture(), "teacher", 403)
    with book.database.transaction() as db:
        assert db.execute("SELECT count(*) FROM mistake_images").fetchone()[0] == 0


def test_revoked_membership_during_ocr_hides_picture(book, monkeypatch):
    def read(content, timeout):
        with book.database.transaction(write=True) as db:
            db.execute("DELETE FROM course_members WHERE learner_id='one'")
        return "不可返回的文字"

    monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=read))
    response = upload(book, picture(), status=403)
    assert response["code"] == "ACCESS_DENIED" and "text" not in response


def _suggestion(book, **changes):
    data = {k: v for k, v in book.draft.items() if k != "clientId"}
    return book.call("one", BASE + "/suggest", data | changes)


def test_suggestion_only_sees_catalog_and_corrected_input(book, monkeypatch):
    def complete(messages, **opts):
        data = json.loads(messages[-1]["content"])
        assert data["题干"] == book.draft["stem"] and data["学生作答"] == book.draft["answer"]
        assert len(data["目录"]) == 2 and data["目录"][1]["名称"] == "内存"
        assert all(key not in messages[-1]["content"] for key in ("course-a", "point-a", "confirm-1"))
        return '{"index":2,"cause":"公式记错"}'

    monkeypatch.setattr(suggest.settings, "chat", lambda db: SimpleNamespace(complete=complete))
    assert _suggestion(book) == {"pointId": "extra", "cause": "公式记错", "notice": None}
    assert book.call("one", BASE)["items"] == []


def test_restricted_or_identifying_content_stays_manual(book, monkeypatch):
    monkeypatch.setattr(suggest.settings, "chat", lambda db: pytest.fail("敏感材料不应进入模型"))
    assert _suggestion(book, stem="姓名：合成测试")["notice"]
    publish(book)
    assert _suggestion(book)["notice"]
    assert _suggestion(book, pointId="extra", stem="ＦＣＦＳ 的含义")["notice"]


@pytest.mark.parametrize(
    "text",
    [
        "invalid",
        "{}",
        '{"index":3,"cause":"计算失误"}',
        '{"index":1,"cause":"自造分类"}',
        '{"index":1,"cause":"审题不清","analysis":"额外答案"}',
        None,
    ],
)
def test_suggestion_failures_fall_back_to_manual(book, monkeypatch, text):
    def complete(*args, **opts):
        if not text:
            raise ProviderError("MODEL_UNAVAILABLE")
        return text

    monkeypatch.setattr(suggest.settings, "chat", lambda db: SimpleNamespace(complete=complete))
    response = _suggestion(book)
    assert response["notice"] and response["pointId"] is None and response["cause"] is None
    assert book.call("one", BASE, book.draft, 201)["cause"] is None


def test_ignored_photo_insert_does_not_start_ocr(book, monkeypatch):
    monkeypatch.setattr(images, "create_ocr", lambda: pytest.fail("原图保存失败不得继续识别"))
    with book.database.transaction(write=True) as db:
        db.execute(
            "CREATE TRIGGER skip_image BEFORE INSERT ON mistake_images BEGIN SELECT RAISE(IGNORE); END"
        )
    assert upload(book, picture(), status=503)["code"] == "STORAGE_UNAVAILABLE"
