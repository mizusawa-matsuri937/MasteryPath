from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.main import create_app
from server.migrate import MIGRATION_DIRS


@pytest.fixture
def storage(tmp_path):
    return tmp_path / "mastery.sqlite3"


@pytest.fixture
def clock():
    class Clock:
        now = 1798628400000

        def __call__(self):
            return self.now

    return Clock()


@pytest.fixture
def factory(storage, clock):
    def start(**options):
        options.setdefault("engine", object())
        options.setdefault("clock", clock)
        options.setdefault("include_learning", False)
        return create_app(
            storage,
            migration_dirs=(MIGRATION_DIRS[0], Path(__file__).parent / "migrations"),
            **options,
        )

    return start


@pytest.fixture
def client(factory):
    with TestClient(factory()) as active:
        assert active.get("/api/v1/session").status_code == 200
        yield active


@pytest.fixture
def study(client):
    """从真实个人空间取得测试题的归属，不使用客户端身份参数。"""
    learner = client.get("/api/v1/session").json()["learnerId"]
    path = client.post("/api/v1/paths", json={"topic": "操作系统"}).json()
    scope = path["id"]
    modules = [
        {
            "title": "进程管理",
            "points": [{"name": "进程调度", "type": "概念"}, {"name": "进程通信", "type": "流程"}],
        }
    ]
    saved = client.put(
        f"/api/v1/paths/{scope}",
        json={"topic": path["topic"], "goal": "", "libraryIds": [], "revision": 1, "modules": modules},
    ).json()
    return {"learner_id": learner, "scope_id": scope, "point_id": saved["modules"][0]["points"][0]["id"]}
