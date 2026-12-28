"""使用正式迁移、会话、权限、判分和资料索引，仅替换模型调用。"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from learning.library import create_engine
from learning.providers.embedding import LocalEncoder
from learning.providers.remote import ProviderError
from learning.tutor import router, shared
from server.context import Services, Session, current_session
from server.db import Database
from server.http import install_error_handlers
from server.migrate import migrate

CLOCK = 1_798_628_400_000


class Model:
    def __init__(self):
        self.endpoint = SimpleNamespace(url="http://127.0.0.1", local=True)
        self.model = "test-double"
        self.response = ["来自资料 [", "1]", "。无效引用[", "9]。"]
        self.calls = []
        self.outputs = []

    def stream(self, messages, **options):
        self.calls.append(messages)
        for part in self.response:
            if isinstance(part, Exception):
                raise part
            if callable(part):
                part()
            else:
                yield part

    def complete(self, messages, **options):
        self.calls.append(messages)
        if not self.outputs:
            raise ProviderError("MODEL_UNAVAILABLE")
        value = self.outputs.pop(0)
        return value() if callable(value) else value


@pytest.fixture
def lab(tmp_path, monkeypatch):
    store = Database(tmp_path / "tutor.sqlite3")
    migrate(store)
    with store.connection() as db:
        db.executescript(f"""
            INSERT INTO learners VALUES('a',1),('b',1);
            INSERT INTO sessions VALUES('s1','a',1,{CLOCK + 100 * 86_400_000}),('s2','b',1,{CLOCK + 100 * 86_400_000});
            INSERT INTO scopes VALUES('p','PATH');
            INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('p','a','操作系统','理解调度',1,1);
            INSERT INTO modules VALUES('m','p','进程管理',1);
            INSERT INTO points VALUES('pt','p','m','进程调度','概念',1,1);
            INSERT INTO libraries VALUES('l','a','我的讲义',1);
            INSERT INTO scope_libraries VALUES('p','l',1);
        """)
    state = SimpleNamespace(model=Model(), now=CLOCK, store=store)
    services = Services(store, create_engine(encoder=LocalEncoder()), lambda: state.now)
    state.session = Session(services, "s1")
    state.other = Session(services, "s2")
    monkeypatch.setattr(shared, "get_chat", lambda db: state.model)
    app = FastAPI()
    app.include_router(router)
    install_error_handlers(app)
    app.dependency_overrides[current_session] = lambda: state.session
    with TestClient(app) as client:
        state.client = client
        yield state
