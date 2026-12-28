from contextlib import ExitStack
from secrets import token_hex
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server.context import ApiError
from server.wechat import router
from server.wechat.adapter import Configuration, ProviderFailure, WeChat, provider


class Offline(WeChat):
    def __init__(self):
        super().__init__(Configuration("synthetic-app", token_hex(), "synthetic-template"))
        self.codes = {}
        self.deliveries = []
        self.exchange_hook = None
        self.prepare_hook = None
        self.send_hook = None
        self.ready = True

    def grant_code(self, subject="subject-a"):
        code = token_hex()
        self.codes[code] = subject
        return code

    def exchange(self, code):
        if self.exchange_hook:
            self.exchange_hook()
        if code not in self.codes:
            raise ApiError(422, "WECHAT_CODE_INVALID", "无效临时凭据")
        return self.codes.pop(code)

    def prepare(self):
        if self.prepare_hook:
            self.prepare_hook()
        if not self.ready:
            raise ProviderFailure("UNAVAILABLE")
        return "simulated"

    def send(self, credential, subject, count):
        self.deliveries.append((subject, count))
        if self.send_hook:
            self.send_hook()


@pytest.fixture
def wx(factory, clock):
    service = factory()
    gateway = Offline()
    service.include_router(router, prefix="/api/v1")
    service.dependency_overrides[provider] = lambda: gateway
    with ExitStack() as stack:

        def new():
            client = stack.enter_context(TestClient(service))
            assert client.get("/api/v1/session").status_code == 200
            return client

        device = new()
        yield SimpleNamespace(
            client=device,
            gateway=gateway,
            code=gateway.grant_code,
            clock=clock,
            db=service.state.services.database,
            new=new,
        )


def wxpost(client, path, data=None, status=200):
    response = client.post("/api/v1/wechat/" + path, json=data or {})
    assert response.status_code == status, (path, response.status_code)
    return response.json() if response.content else None


def current(client):
    return client.get("/api/v1/auth/me").json()


def start(wx, subject="subject-a"):
    return wxpost(wx.client, "login", {"code": wx.code(subject)})


def onboard(wx, subject="subject-a"):
    ticket = start(wx, subject)
    return wxpost(
        wx.client, "confirm", {"ticket": ticket["ticket"], "confirm": True, "displayName": "同学"}
    )
