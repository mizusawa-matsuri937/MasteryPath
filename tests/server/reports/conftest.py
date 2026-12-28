import secrets

import pytest
from fastapi.testclient import TestClient

from server.context import COOKIE_NAME, session_hash
from server.main import create_app
from server.reports import advice

from .history import END, PEOPLE, START, seed


@pytest.fixture
def room(storage, clock, monkeypatch):
    def forbidden(*args):
        raise AssertionError("未安装测试替身时禁止初始化外部服务。")

    monkeypatch.setattr(advice.settings, "chat", forbidden)
    clock.now = END
    app = create_app(storage, engine=object(), clock=clock, include_learning=False)
    with TestClient(app) as client:
        store = app.state.services.database
        tokens = {p: secrets.token_urlsafe(32) for p in PEOPLE}
        with store.transaction(write=True) as db:
            seed(db)
            for person, token in tokens.items():
                db.execute(
                    """INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at)
                               VALUES (?,?,?,?)""",
                    (session_hash(token), person + "-account", START, END + 86400000),
                )

        def enter(person):
            client.cookies.clear()
            if person:
                client.cookies[COOKIE_NAME] = tokens[person]
            else:
                assert client.get("/api/v1/session").status_code == 200
            return client

        yield store, enter
