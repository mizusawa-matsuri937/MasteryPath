"""受控推理出口。凭据只进入请求头，例外与日志不得包含输入或远端响应。"""

import ipaddress
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import quota


class ProviderError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


_CREDENTIAL = re.compile(
    r"(?i)\b(?:sk-[\w-]{10,}|bearer\s+[^\s]+|gh[pousr]_\w+|eyJ[\w-]+\.[\w-]+\.[\w-]+)"
    r"|(?:api[_ -]?key|password|appsecret|密码|密钥|口令|身份材料|证件照片|家庭住址|住址|籍贯)"
    r"\s*[:=：]?"
)
_CONTACT = re.compile(
    r"(?<![A-Za-z0-9.+_-])[a-zA-Z0-9.+_-]{1,256}@[\w.-]{1,256}\.\w+|(?<!\d)(?:\+?86[\s-]?)?1[3-9](?:[\s-]?\d){9}(?!\d)"
    r"|(?<!\d)\d{17}[\dXx](?!\d)|(?<!\d)\d{8,}(?!\d)"
)
_LABELED = re.compile(
    r"(?:学生姓名|姓名|学号|工号|班级|身份证号?|微信(?:号|ID|账号|昵称)?|电话|手机|邮箱|姓名拼音|QQ号?|"
    r"student[_ ]?id|full[_ ]?name)\s*[:：=]\s*[^,，。;；\n]+",
    re.IGNORECASE,
)
_UNRESOLVED = re.compile(
    r"(?:我叫|我是[\u4e00-\u9fff]{2,4}(?:同学|老师)|(?:学生|老师|教师)姓名|"
    r"姓名|学号|工号|学籍号|准考证号|身份证|微信(?:号|ID|账号|昵称)|手机号|联系电话|"
    r"联系地址|家庭地址|收件人|出生日期|紧急联系人|QQ(?:号|ID|账号)?[:=]?\w+|"
    r"(?:联系|加我|我的)(?:QQ|微信|邮箱|手机|电话)|(?:wechat|weixin|wx)(?:id|号|账号|[:=])|"
    r"\bmy name is\b|\bstudent[_ ]?id\b|\bfull[_ ]?name\b|https?://\S+[\?#])",
    re.IGNORECASE,
)


def deidentify(text: str) -> str:
    """只发送必要的脱敏文字。拒绝凭据、难以自动消除的身份上下文。"""
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    if _CREDENTIAL.search(unicodedata.normalize("NFKC", text)):
        raise ProviderError("UNSAFE_INPUT")
    text = _LABELED.sub("[已隐去]", text)
    text = _CONTACT.sub("[已隐去]", text)
    check = unicodedata.normalize("NFKC", text)
    compact = "".join(check.split())
    if (
        "@" in check
        or _UNRESOLVED.search(check)
        or _UNRESOLVED.search(compact)
        or _CONTACT.search(compact)
        or _LABELED.search(compact)
        or _CREDENTIAL.search(compact)
    ):
        raise ProviderError("UNSAFE_INPUT")
    return text


@dataclass(frozen=True)
class Endpoint:
    url: str
    key: str = field(default="", repr=False)
    remote_enabled: bool = False
    transport: httpx.BaseTransport | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, prefix: str, suffix: str) -> "Endpoint":
        base = os.getenv(f"MP_{prefix}_BASE_URL", "").strip().rstrip("/")
        return cls(
            base + suffix if base else "",
            os.getenv(f"MP_{prefix}_API_KEY", ""),
            os.getenv("MP_REMOTE_ENABLED") == "1",
        )

    @property
    def local(self) -> bool:
        try:
            parsed = urlsplit(self.url)
            _ = parsed.port  # 解析非法端口时应在发请求前失败。
            if (
                not parsed.hostname
                or parsed.scheme not in ("http", "https")
                or parsed.username is not None
                or parsed.query
                or parsed.fragment
                or "\\" in self.url
                or any(c.isspace() for c in self.url)
            ):
                raise ProviderError("INVALID_ENDPOINT")
            if parsed.hostname == "localhost":
                return True
            try:
                return ipaddress.ip_address(parsed.hostname).is_loopback
            except ValueError:
                return False
        except ValueError:
            raise ProviderError("INVALID_ENDPOINT") from None

    def validate(self) -> None:
        if not self.local and not (
            self.remote_enabled and self.url.startswith("https://") and self.key.strip()
        ):
            raise ProviderError("REMOTE_DISABLED")

    def clean(self, text: str) -> str:
        return text if self.local else deidentify(text)

    def client(self, timeout: float) -> httpx.Client:
        self.validate()
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        counter = os.getenv("MP_EVAL_LEDGER")

        def meter(request: httpx.Request):
            if counter:
                try:
                    quota.charge(Path(counter), request)
                except quota.QuotaError:
                    raise ProviderError("VERIFICATION_LIMIT") from None

        return httpx.Client(
            headers=headers,
            event_hooks={"request": [meter]} if counter else None,
            timeout=timeout,
            trust_env=False,
            follow_redirects=False,
            transport=self.transport,
        )

    def post(self, body: dict, timeout: float) -> dict:
        try:
            with self.client(timeout) as client:
                response = client.post(self.url, json=body)
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ProviderError("INVALID_RESPONSE")
                return data
        except httpx.TimeoutException:
            raise ProviderError("PROVIDER_TIMEOUT") from None
        except (httpx.HTTPError, ValueError, UnicodeError):
            raise ProviderError("PROVIDER_UNAVAILABLE") from None


def safe_for_chunk_export(pages: list[str]) -> bool:
    """分段会割裂身份标签和内容。整份资料及跨行、跨页拼接均无须脱敏才允许外发。"""
    text = "\n".join(pages)
    try:
        if deidentify(text) != text:
            return False
        compact = "".join(text.split())
        return compact == text or deidentify(compact) == compact
    except ProviderError:
        return False
