"""Fixed-origin HTTPS adapter. Errors and repr never expose provider response bodies or URLs."""

import http.client
import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.parse import urlencode

from fastapi import Depends

from server.context import ApiError

_HOST = "api.weixin.qq.com"
_MAX_RESPONSE = 65_536


@dataclass(frozen=True)
class Configuration:
    app_id: str = ""
    secret: str = field(default="", repr=False)
    template: str = ""
    count_field: str = "thing1"
    state: str = "formal"

    @property
    def enabled(self):
        return bool(self.app_id and self.secret)

    @property
    def template_id(self) -> str | None:
        if (
            self.enabled
            and self.template
            and self.state in {"formal", "trial", "developer"}
            and re.fullmatch(r"(thing|number)[1-9][0-9]*", self.count_field)
        ):
            return self.template
        return None


class ProviderFailure(Exception):
    def __init__(self, outcome: str):
        super().__init__(outcome)
        self.outcome = outcome


def _call(path: str, *, query: dict | None = None, payload: dict | None = None) -> dict:
    # Do not use a generic request logger: the login and messaging protocols
    # place sensitive parameters in the query string.
    conn = http.client.HTTPSConnection(_HOST, timeout=5)
    try:
        url = path + ("?" + urlencode(query) if query else "")
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        conn.request(
            "POST" if data is not None else "GET", url, data, {"Content-Type": "application/json"}
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderFailure("HTTP_ERROR")
        body = response.read(_MAX_RESPONSE + 1)
        if not body or len(body) > _MAX_RESPONSE:
            raise ProviderFailure("INVALID_RESPONSE")
        value = json.loads(body)
        if not isinstance(value, dict):
            raise ProviderFailure("INVALID_RESPONSE")
        return value
    except (http.client.HTTPException, OSError, ValueError, RecursionError):
        raise ProviderFailure("UNAVAILABLE") from None
    finally:
        conn.close()


def _valid(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 2048
        and value.isascii()
        and value.isprintable()
        and not any(c.isspace() for c in value)
    )


class WeChat:
    def __init__(self, config: Configuration):
        self.config = config
        self._credential = ""
        self._refresh_at = 0.0
        self._lock = Lock()

    def require_login(self):
        if not self.config.enabled:
            raise ApiError(503, "WECHAT_UNAVAILABLE", "微信登录未配置，请改用账号密码。")

    def exchange(self, code: str) -> str:
        self.require_login()
        try:
            data = _call(
                "/sns/jscode2session",
                query={
                    "appid": self.config.app_id,
                    "secret": self.config.secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
        except ProviderFailure:
            raise ApiError(
                503, "WECHAT_UNAVAILABLE", "微信暂时无法登录，请稍后重试或改用账号密码。"
            ) from None
        error = data.get("errcode", 0)
        if error in (40029, 40163, 40226):
            raise ApiError(422, "WECHAT_CODE_INVALID", "登录凭证不可用，请重新授权。")
        if error == 45011:
            raise ApiError(429, "WECHAT_RATE_LIMIT", "微信请求过于频繁，请稍后再试。")
        subject = data.get("openid")
        if type(error) is not int or error or not _valid(subject) or not _valid(data.get("session_key")):
            raise ApiError(503, "WECHAT_UNAVAILABLE", "微信身份无法核验，请重新授权或改用账号密码。")
        # This app never handles encrypted profile data, so the platform key
        # is not used, persisted or returned.
        return subject

    def prepare(self) -> str:
        if not self.config.template_id:
            raise ProviderFailure("NOT_CONFIGURED")
        with self._lock:
            now = monotonic()
            if self._credential and now < self._refresh_at:
                return self._credential
            result = _call(
                "/cgi-bin/stable_token",
                payload={
                    "grant_type": "client_credential",
                    "appid": self.config.app_id,
                    "secret": self.config.secret,
                    "force_refresh": False,
                },
            )
            credential, expires = result.get("access_token"), result.get("expires_in")
            if (
                result.get("errcode")
                or not _valid(credential)
                or type(expires) is not int
                or expires <= 0
            ):
                raise ProviderFailure("CREDENTIAL_UNAVAILABLE")
            self._credential = credential
            self._refresh_at = now + max(0, min(expires, 7200) - 300)
            return credential

    def send(self, credential: str, subject: str, count: int) -> None:
        if not self.config.template_id or count <= 0 or not credential or not subject:
            raise ProviderFailure("INVALID_REQUEST")
        name = self.config.count_field
        summary = str(count) if name.startswith("number") else f"待复习 {count} 个知识点"
        result = _call(
            "/cgi-bin/message/subscribe/send",
            query={"access_token": credential},
            payload={
                "touser": subject,
                "template_id": self.config.template_id,
                "page": "pages/reviews/index",
                "miniprogram_state": self.config.state,
                "lang": "zh_CN",
                "data": {name: {"value": summary}},
            },
        )
        code = result.get("errcode")
        if type(code) is not int:
            raise ProviderFailure("INVALID_RESPONSE")
        if code in (40001, 40014, 42001):
            with self._lock:
                if credential == self._credential:
                    self._refresh_at = 0.0
            raise ProviderFailure("CREDENTIAL_EXPIRED")
        if code == 43101:
            raise ProviderFailure("UNAUTHORIZED")
        if code:
            raise ProviderFailure("REJECTED")


@lru_cache(maxsize=1)
def provider() -> WeChat:
    config = Configuration(
        app_id=os.getenv("MP_WECHAT_APP_ID", "").strip(),
        secret=os.getenv("MP_WECHAT_APP_SECRET", "").strip(),
        template=os.getenv("MP_WECHAT_TEMPLATE_ID", "").strip(),
        count_field=os.getenv("MP_WECHAT_COUNT_FIELD", "thing1").strip(),
        state=os.getenv("MP_WECHAT_MINIPROGRAM_STATE", "formal").strip(),
    )
    return WeChat(config)


Gateway = Annotated[WeChat, Depends(provider)]
