"""OpenAI 兼容的聊天、JSON 及 SSE。业务层控制预检、重试与结果持久化。"""

import json
import os
from collections.abc import Iterator, Sequence
from time import monotonic
from urllib.parse import urlsplit

import httpx

from .remote import Endpoint, ProviderError


class Chat:
    def __init__(self, endpoint: Endpoint, model: str):
        self.endpoint, self.model = endpoint, model

    @classmethod
    def from_env(cls) -> "Chat":
        return cls(
            Endpoint.from_env("LLM", "/chat/completions"),
            os.getenv("MP_LLM_MODEL", "").strip(),
        )

    def _body(
        self, messages: Sequence[dict[str, str]], stream: bool, as_json: bool, max_tokens: int
    ) -> dict:
        if not self.model or not self.endpoint.url:
            raise ProviderError("MODEL_UNAVAILABLE")
        self.endpoint.validate()
        # 只传角色和必要文本，杜绝用户、会话、课程或资料库标识透传。
        if not messages or any(
            m.get("role") not in {"system", "user", "assistant"} or not isinstance(m.get("content"), str)
            for m in messages
        ):
            raise ProviderError("INVALID_MESSAGES")
        body = {
            "model": self.model,
            "messages": [
                {"role": m["role"], "content": self.endpoint.clean(m["content"])} for m in messages
            ],
            "stream": stream,
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if as_json:
            body["response_format"] = {"type": "json_object"}
        if urlsplit(self.endpoint.url).hostname == "api.deepseek.com":
            body["thinking"] = {"type": "disabled"}
        return body

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        as_json: bool = False,
        timeout: float = 15,
        max_tokens: int = 1500,
    ) -> str:
        data = self.endpoint.post(self._body(messages, False, as_json, max_tokens), timeout)
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if (
                choice.get("finish_reason") not in ("stop", None)
                or not isinstance(content, str)
                or not content.strip()
            ):
                raise ProviderError("INVALID_RESPONSE")
            if as_json and not isinstance(json.loads(content), dict):
                raise ProviderError("INVALID_RESPONSE")
            return content
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            raise ProviderError("INVALID_RESPONSE") from None

    def stream(
        self, messages: Sequence[dict[str, str]], *, timeout: float = 15, max_tokens: int = 900
    ) -> Iterator[str]:
        body = self._body(messages, True, False, max_tokens)
        deadline = monotonic() + timeout
        received = False
        try:
            with (
                self.endpoint.client(timeout) as client,
                client.stream("POST", self.endpoint.url, json=body) as response,
            ):
                response.raise_for_status()
                for line in response.iter_lines():
                    if monotonic() > deadline:
                        raise ProviderError("PROVIDER_TIMEOUT")
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        if received:
                            return
                        raise ProviderError("INVALID_RESPONSE")
                    event = json.loads(payload)
                    if "error" in event:
                        raise ProviderError("PROVIDER_UNAVAILABLE")
                    if not event.get("choices"):
                        continue
                    choice = event["choices"][0]
                    if choice.get("finish_reason") not in (None, "stop"):
                        raise ProviderError("STREAM_INTERRUPTED")
                    content = choice["delta"].get("content")
                    if content:
                        if not isinstance(content, str):
                            raise ProviderError("INVALID_RESPONSE")
                        received |= bool(content.strip())
                        yield content
            # 传输了若干 delta 却没有结束标识，不能把半截回答当完整记录。
            raise ProviderError("STREAM_INTERRUPTED")
        except httpx.TimeoutException:
            raise ProviderError("PROVIDER_TIMEOUT") from None
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, AttributeError):
            raise ProviderError("STREAM_INTERRUPTED" if received else "PROVIDER_UNAVAILABLE") from None
