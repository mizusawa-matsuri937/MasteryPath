"""Check the wire format with the socket constructor replaced. No external requests or real credentials."""

import json
from secrets import token_hex
from urllib.parse import parse_qs, urlsplit

import pytest

from server.context import ApiError
from server.wechat import adapter
from server.wechat.adapter import Configuration, ProviderFailure, WeChat


@pytest.fixture
def wire(monkeypatch):
    calls = []
    replies = []

    class NoSocket:
        def __init__(self, host, timeout):
            assert host == "api.weixin.qq.com"
            assert timeout == 5

        def request(self, method, url, data, headers):
            parts = urlsplit(url)
            calls.append((method, parts.path, parse_qs(parts.query), json.loads(data) if data else None))
            self.response = replies.pop(0)

        def getresponse(self):
            if isinstance(self.response, Exception):
                raise self.response
            self.status = self.response[0]
            return self

        def read(self, limit):
            content = self.response[1]
            return (content if isinstance(content, bytes) else json.dumps(content).encode())[:limit]

        def close(self):
            pass

    monkeypatch.setattr(adapter.http.client, "HTTPSConnection", NoSocket)
    return calls, replies


def configured(count_field="thing1"):
    return WeChat(Configuration("test-app", token_hex(), "test-template", count_field, "trial"))


@pytest.mark.parametrize("field,summary", [("thing3", "待复习 2 个知识点"), ("number7", "2")])
def test_code_exchange_stable_cache_and_minimal_count_template(wire, field, summary):
    calls, replies = wire
    peer = configured(field)
    subject, temporary, access = token_hex(), token_hex(), token_hex()
    replies.extend(
        [
            (200, {"openid": subject, "session_key": token_hex(), "unionid": token_hex()}),
            (200, {"access_token": access, "expires_in": 7200}),
            (200, {"errcode": 0}),
        ]
    )
    assert peer.exchange(temporary) == subject
    assert peer.prepare() == access
    peer.send(peer.prepare(), subject, 2)
    assert len(calls) == 3
    assert calls[0][:2] == ("GET", "/sns/jscode2session")
    assert calls[0][2]["js_code"] == [temporary]
    assert calls[0][2]["grant_type"] == ["authorization_code"]
    assert calls[1][:3] == ("POST", "/cgi-bin/stable_token", {})
    assert calls[1][3]["force_refresh"] is False
    assert calls[2][:2] == ("POST", "/cgi-bin/message/subscribe/send")
    assert calls[2][2]["access_token"] == [access]
    assert calls[2][3] == {
        "touser": subject,
        "template_id": "test-template",
        "lang": "zh_CN",
        "page": "pages/reviews/index",
        "miniprogram_state": "trial",
        "data": {field: {"value": summary}},
    }
    assert peer.config.secret not in repr(peer.config) and access not in repr(peer)


@pytest.mark.parametrize(
    "reply,expected",
    [
        ((302, {}), 503),
        ((200, {}), 503),
        ((200, {"openid": "alone"}), 503),
        ((200, b"malformed"), 503),
        ((200, b"x" * 70_000), 503),
        ((200, {"errcode": 40029}), 422),
        ((200, {"errcode": 45011}), 429),
        (TimeoutError(), 503),
    ],
)
def test_failure_is_safe_and_never_follows_redirects(wire, reply, expected):
    calls, replies = wire
    replies.append(reply)
    peer = configured()
    code = token_hex()
    with pytest.raises(ApiError) as failure:
        peer.exchange(code)
    assert failure.value.status == expected and len(calls) == 1
    assert code not in str(failure.value) and peer.config.secret not in repr(failure.value)


@pytest.mark.parametrize(
    "reply,expected",
    [
        ({"errcode": 43101}, "UNAUTHORIZED"),
        ({"errcode": 47003}, "REJECTED"),
        ({"errcode": 40014}, "CREDENTIAL_EXPIRED"),
        ({"errcode": False}, "INVALID_RESPONSE"),
    ],
)
def test_delivery_rejection_is_classified_and_never_replayed(wire, reply, expected):
    calls, replies = wire
    replies.append((200, reply))
    with pytest.raises(ProviderFailure) as failure:
        configured().send(token_hex(), token_hex(), 1)
    assert failure.value.outcome == expected and len(calls) == 1
