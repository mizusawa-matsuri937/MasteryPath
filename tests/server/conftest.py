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
