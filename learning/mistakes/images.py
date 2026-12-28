"""先保存本人原图，再在事务外限时识别。失败与迟到均不写入或覆盖确认稿。"""

from asyncio import to_thread, wait_for
from io import BytesIO
from sqlite3 import IntegrityError
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile
from PIL import Image

from learning.providers.ocr import create_ocr
from learning.providers.remote import ProviderError
from server.context import ApiError, Current, Session, denied, identifier
from server.inputs import ObjectId, has_content

from .records import student

router = APIRouter(prefix="/mistakes")
MAX_IMAGE = 2_000_000
# 给接口响应和客户端回填保留时间。浏览器和小程序另外从用户确认上传时起计时。
OCR_SECONDS = 4.7
_ERRORS = {
    "OCR_TIMEOUT": "识别超时。原图已保留，请对照手动填写。",
    "OCR_FAILED": "未能识别清晰文字。原图已保留，请手动填写。",
    "OCR_NOT_REVIEWED": "图片未经去标识审核，未向外部服务发送。原图已保留，请手动填写。",
    "OCR_UNAVAILABLE": "识别服务暂不可用。原图已保留，请手动填写。",
}


def _media(content: bytes) -> str:
    if len(content) > MAX_IMAGE:
        raise ApiError(413, "IMAGE_TOO_LARGE", "请先将题图压缩到 2 MB 以内。")
    try:
        with Image.open(BytesIO(content), formats=["JPEG", "PNG"]) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise ValueError
            media = "image/jpeg" if image.format == "JPEG" else "image/png"
            image.verify()
        with Image.open(BytesIO(content), formats=["JPEG", "PNG"]) as image:
            image.load()
        return media
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError, OverflowError):
        raise ApiError(422, "INVALID_IMAGE", "请上传可读取的 JPEG 或 PNG 静态题图。") from None


def _save(session: Session, scope: str, content: bytes) -> tuple[str, str]:
    with session.transaction() as (db, learner):
        student(db, learner, scope)
    media = _media(content)
    key = identifier()
    with session.transaction(write=True) as (db, actor):
        if actor != learner:
            raise denied()
        student(db, learner, scope)
        if not db.execute(
            "SELECT 1 FROM points WHERE scope_id=? AND active=1 LIMIT 1", (scope,)
        ).fetchone():
            raise ApiError(409, "NO_ACTIVE_POINT", "本班尚无可选的知识点。")
        stored = db.execute(
            """INSERT INTO mistake_images(id,learner_id,scope_id,media_type,content,uploaded_at)
               VALUES(?,?,?,?,?,?)""",
            (key, learner, scope, media, content, session.services.clock()),
        )
        if stored.rowcount != 1:
            raise IntegrityError("未能保存原图。")
    return learner, key


def _read(content: bytes, deadline: float) -> str:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    text = create_ocr().read(content, timeout=remaining)
    if not isinstance(text, str) or not has_content(text) or "\x00" in text:
        raise ProviderError("OCR_FAILED")
    return text.strip()


def _recheck(session: Session, learner: str, scope: str):
    with session.transaction() as (db, actor):
        if actor != learner:
            raise denied()
        student(db, actor, scope)


@router.post("/ocr")
async def recognize(
    session: Current,
    scopeId: Annotated[str, Form(min_length=1, max_length=128)],
    file: Annotated[UploadFile, File()],
):
    deadline = monotonic() + OCR_SECONDS
    content = await file.read(MAX_IMAGE + 1)
    learner, key = await to_thread(_save, session, scopeId, content)
    code, text = "OK", ""
    try:
        text = await wait_for(
            to_thread(_read, content, deadline), timeout=max(0, deadline - monotonic())
        )
        if monotonic() > deadline:
            raise TimeoutError
    except TimeoutError:
        code = "OCR_TIMEOUT"
    except ProviderError as exc:
        if exc.code in _ERRORS:
            code = exc.code
        elif exc.code == "PROVIDER_TIMEOUT":
            code = "OCR_TIMEOUT"
        else:
            code = "OCR_UNAVAILABLE"
    except (RuntimeError, OSError, ValueError):
        code = "OCR_FAILED"
    await to_thread(_recheck, session, learner, scopeId)
    return {
        "imageId": key,
        "code": code,
        "text": text if code == "OK" else "",
        "notice": _ERRORS.get(code),
    }


@router.get("/images/{image_id}")
def picture(image_id: ObjectId, session: Current):
    with session.transaction() as (db, learner):
        row = db.execute(
            """SELECT i.scope_id,i.media_type FROM mistake_images i LEFT JOIN mistakes m ON m.image_id=i.id
               WHERE i.learner_id=? AND i.id=? AND m.deleted_at IS NULL""",
            (learner, image_id),
        ).fetchone()
        if not row:
            raise denied()
        student(db, learner, row["scope_id"])
        body = db.execute("SELECT content FROM mistake_images WHERE id=?", (image_id,)).fetchone()[0]
        return Response(
            body, media_type=row["media_type"], headers={"Content-Security-Policy": "default-src 'none'"}
        )
