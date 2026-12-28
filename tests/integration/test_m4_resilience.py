"""Exercise the production HTTP, report and transaction code under controlled outages.

No real credentials or remote providers. Only the external gateways are replaced.
"""

from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image

from learning.mistakes import images
from learning.providers.remote import ProviderError
from server.db import Database
from server.main import create_app
from server.wechat.adapter import ProviderFailure, provider
from server.wechat.dispatch import dispatch
from tests.server.wechat.conftest import Offline
from tools.classroom import API, get, login, request
from tools.rehearsal import BEIJING, Timeline, generate


def test_outages_leave_recovery_and_cross_client_progress_intact(tmp_path, monkeypatch):
    for name in ("MP_LLM_MODEL", "MP_EMBED_MODEL", "MP_LLM_BASE_URL", "MP_EMBED_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    now = datetime(2026, 12, 30, 19, 0, tzinfo=BEIJING)
    clock = Timeline(now)
    path, users = generate(tmp_path / "class", now)
    app = create_app(path, clock=clock)
    gateway = Offline()
    app.dependency_overrides[provider] = lambda: gateway
    with TestClient(app) as desktop, TestClient(app) as device, TestClient(app) as teacher:
        who = login(desktop, users["student1"])
        login(teacher, users["teacher"])

        def wx(c, route, **body):
            return request(c, "POST", "/wechat/" + route, json=body)

        wx(desktop, "bind", code=gateway.grant_code(), confirm=True)
        get(device, "/session")
        assert wx(device, "login", code=gateway.grant_code())["learnerId"] == who["learnerId"]
        initial = get(device, "/reviews")
        assert initial["items"] and initial == get(desktop, "/reviews")
        grant = wx(device, "subscription/challenge", code=gateway.grant_code())
        action = {"grantId": grant["grantId"], "enabled": True, "result": "accept"}
        assert wx(device, "subscription", **action)["remaining"] == 1
        assert wx(device, "subscription", **action)["remaining"] == 1

        def unavailable():
            raise ProviderFailure("UNAVAILABLE")

        gateway.send_hook = unavailable
        db = Database(path)
        assert dispatch(db, gateway, clock, send=True)["counts"]["FAILED"] == 1
        dispatch(db, gateway, clock, send=True)
        assert len(gateway.deliveries) == 1
        assert get(device, "/reviews") == initial == get(desktop, "/reviews")

        course = next(c for c in get(desktop, "/courses")["items"] if c["name"] == "操作系统原理")["id"]
        filters = {"scopeId": course, "start": "2026-12-23", "end": "2026-12-30"}
        summary = teacher.get(API + "/reports/classroom", params=filters).json()
        assert summary["status"] == "READY" and summary["causes"] == [{"name": "概念不清", "count": 6}]
        assert (
            request(teacher, "POST", "/reports/classroom/advice", json=filters)["status"]
            == "UNAVAILABLE"
        )
        assert teacher.get(API + "/reports/classroom", params=filters).json() == summary
        personal = desktop.get(API + "/reports/personal", params=filters).json()
        assert personal["reviews"]["rate"] == 0.5
        assert device.get(API + "/reports/personal", params=filters).json() == personal
        small = next(c for c in get(teacher, "/courses")["items"] if c["name"] != "操作系统原理")
        protected = teacher.get(
            API + "/reports/classroom", params=filters | {"scopeId": small["id"]}
        ).json()
        assert protected["status"] == "HIDDEN" and not protected["points"]

        def no_image(*args, **kwargs):
            raise ProviderError("PROVIDER_TIMEOUT")

        monkeypatch.setattr(images, "create_ocr", lambda: SimpleNamespace(read=no_image))
        data = BytesIO()
        Image.new("RGB", (400, 260), "white").save(data, "PNG")
        upload = request(
            device,
            "POST",
            "/mistakes/ocr",
            data={"scopeId": course},
            files={"file": ("page.png", data.getvalue(), "image/png")},
        )
        assert upload["code"] == "OCR_TIMEOUT" and upload["text"] == ""
        assert desktop.get(API + "/mistakes/images/" + upload["imageId"]).content == data.getvalue()
        source = get(device, "/mistakes?scopeId=" + course)["items"][0]
        inputs = {
            "scopeId": course,
            "pointId": source["pointId"],
            "stem": "运行中进程等待磁盘时，会进入哪个状态？",
            "answer": "就绪",
        }
        suggestion = request(desktop, "POST", "/mistakes/suggest", json=inputs)
        assert suggestion["notice"] and suggestion["cause"] is None
        confirmed = request(
            device, "POST", "/mistakes", 201, json=inputs | {"imageId": upload["imageId"]}
        )
        uri = "/mistakes/" + confirmed["mistakeId"]
        assert get(desktop, uri)["stem"] == inputs["stem"]
        assert get(desktop, uri)["round"] == 1
        card = request(device, "POST", uri + "/similar", 201, json={"count": 1})["items"][0]
        assert card["origin"] == "TEACHER"
        submit = {"attemptId": card["attemptId"], "answer": "不确定"}
        saved = request(desktop, "POST", "/attempts/submit", json=submit)
        assert (
            saved["result"] == "incorrect"
            and request(device, "POST", "/attempts/submit", json=submit) == saved
        )
        assert get(device, uri)["round"] == 1 and len(get(desktop, uri)["attempts"]) == 1

        def task_count(client):
            return sum(
                r["scopeId"] == course and r["pointId"] == inputs["pointId"]
                for r in get(client, "/reviews")["items"]
            )

        clock.time = now + timedelta(minutes=9, seconds=59, milliseconds=999)
        assert task_count(device) == task_count(desktop) == 0
        clock.time = now + timedelta(minutes=10)
        assert task_count(device) == task_count(desktop) == 1
