"""密码处理只在写事务之外进行，限制并发的内存开销。"""

from hashlib import scrypt
from hmac import compare_digest
from secrets import token_bytes
from threading import BoundedSemaphore
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, Field, StringConstraints

from server.inputs import Input, require_content

Username = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9一-鿿_.@-]{3,40}$")
]
DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$"),
    AfterValidator(require_content),
]
Password = Annotated[
    str,
    StringConstraints(min_length=8, max_length=128, pattern=r"^[^\x00\r\n]+$"),
    AfterValidator(require_content),
]
Reason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]+$"),
    AfterValidator(require_content),
]


class Credentials(Input):
    model_config = ConfigDict(str_strip_whitespace=False)
    username: Username
    password: str = Field(min_length=1, max_length=128, repr=False)


class Registration(Credentials):
    password: Password = Field(repr=False)
    displayName: DisplayName


class Reset(Input):
    model_config = ConfigDict(str_strip_whitespace=False)
    password: Password = Field(repr=False)
    reason: Reason


_slots = BoundedSemaphore(4)
_SCHEME = "scrypt-v1"


def _derive(password: str, salt: bytes) -> bytes:
    with _slots:
        return scrypt(
            password.encode("utf-8"), salt=salt, n=32768, r=8, p=2, maxmem=64 * 1024 * 1024, dklen=32
        )


def encode(password: str) -> str:
    salt = token_bytes(16)
    return "$".join([_SCHEME, salt.hex(), _derive(password, salt).hex()])


def verify(password: str, digest: str | None) -> bool:
    try:
        scheme, salt, expected = (digest or "").split("$")
        salt, expected = bytes.fromhex(salt), bytes.fromhex(expected)
        if scheme != _SCHEME or len(salt) != 16 or len(expected) != 32:
            raise ValueError
    except ValueError:
        # 无账号或尚无密码的微信账号也执行同一计算，不直接返回。
        _derive(password, token_bytes(16))
        return False
    return compare_digest(_derive(password, salt), expected)
