"""OCR 仅提取文字，不接收学习者、课程或档案标识。"""

import base64
import hashlib
import io
import os
import subprocess
from pathlib import Path
from typing import Protocol

from PIL import Image

from .remote import Endpoint, ProviderError


class Ocr(Protocol):
    def read(self, image: bytes, timeout: float = 5) -> str: ...


def png_without_metadata(image: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(image), formats=["PNG", "JPEG"]) as source:
            if source.width * source.height > 16_000_000:
                raise ProviderError("OCR_TOO_LARGE")
            result = io.BytesIO()
            clean = source.convert("RGB")
            clean.info.clear()
            clean.save(result, format="PNG")
            return result.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ProviderError("OCR_INVALID_IMAGE") from None


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProviderError("OCR_FAILED")
    return value.strip()


class Tesseract:
    def __init__(self, language: str = "chi_sim+eng"):
        self.language = language

    def read(self, image: bytes, timeout: float = 5) -> str:
        try:
            result = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", self.language, "--psm", "6"],
                input=png_without_metadata(image),
                capture_output=True,
                timeout=timeout,
                check=True,
            )
            return _text(result.stdout.decode("utf-8"))
        except subprocess.TimeoutExpired:
            raise ProviderError("OCR_TIMEOUT") from None
        except (OSError, subprocess.CalledProcessError, UnicodeError):
            raise ProviderError("OCR_FAILED") from None


class HttpOcr:
    def __init__(self, endpoint: Endpoint, approved_file: str = ""):
        self.endpoint = endpoint
        self.approved_file = approved_file

    def read(self, image: bytes, timeout: float = 5) -> str:
        self.endpoint.validate()
        if not self.endpoint.local:
            # 满足“同意识别”仍不代表已去除手写姓名等个人信息。
            try:
                reviewed = Path(self.approved_file).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                raise ProviderError("OCR_NOT_REVIEWED") from None
            if hashlib.sha256(image).hexdigest() not in reviewed:
                raise ProviderError("OCR_NOT_REVIEWED")
        payload = {"image": base64.b64encode(png_without_metadata(image)).decode("ascii")}
        return _text(self.endpoint.post(payload, timeout).get("text"))


def create_ocr() -> Ocr:
    if os.getenv("MP_OCR_PROVIDER", "tesseract") == "tesseract":
        return Tesseract(os.getenv("MP_OCR_LANG", "chi_sim+eng"))
    if os.getenv("MP_OCR_PROVIDER") == "http":
        return HttpOcr(
            Endpoint(
                os.getenv("MP_OCR_URL", ""),
                os.getenv("MP_OCR_API_KEY", ""),
                os.getenv("MP_REMOTE_ENABLED") == "1",
            ),
            os.getenv("MP_OCR_APPROVED_IMAGES", ""),
        )
    raise ProviderError("OCR_UNAVAILABLE")
