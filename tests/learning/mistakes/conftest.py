"""复用实际课程、会话和冻结时钟。"""

from tests.learning.course.test_assignments import lab

__all__ = ["lab"]

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from learning.mistakes import router
from server.context import COOKIE_NAME
from server.main import create_app
from tests.learning.course.test_assignments import API, START, _accounts, _teacher_card


@pytest.fixture
def book(tmp_path, monkeypatch):
    # 离线测试只在专门的模型边界测试内安装替身。
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.setenv("MP_LLM_BASE_URL", "")
    monkeypatch.setenv("MP_LLM_MODEL", "")
    state = SimpleNamespace(now=START)
    app = create_app(tmp_path / "book.sqlite3", clock=lambda: state.now)
    if API + "/mistakes" not in app.openapi()["paths"]:
        app.include_router(router, prefix=API)
    with TestClient(app) as client:
        state.database = app.state.services.database
        with state.database.transaction(write=True) as db:
            tokens = _accounts(db, START - 1000)
            state.version = _teacher_card(db)
            state.alternative = _teacher_card(
                db,
                stem="轮转算法的英文缩写是什么？",
                correctAnswer="RR",
                explanation="轮转算法按时间片轮流执行。",
            )

        def request(actor, method, url, **opts):
            return client.request(
                method, API + url, headers={"cookie": f"{COOKIE_NAME}={tokens[actor]}"}, **opts
            )

        def call(actor, url, payload=None, status=200, *, method=None):
            result = request(
                actor, method or ("POST" if payload is not None else "GET"), url, json=payload
            )
            assert result.status_code == status, (url, result.status_code, result.text[:260])
            return result.json() if result.content else None

        state.call = call
        state.request = request
        state.draft = {
            "scopeId": "course-a",
            "pointId": "point-a",
            "stem": "请描述抢占调度。",
            "answer": "按序执行",
            "clientId": "confirm-1",
        }
        state.payload = {
            "title": "调度题",
            "startsAt": "2026-12-30T18:00:00+08:00",
            "deadline": "2026-12-30T20:00:00+08:00",
            "cardVersions": [state.version],
        }
        yield state
