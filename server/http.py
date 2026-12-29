"""同源约束、请求上限与面向客户端的稳定错误体。"""

import os
import re
import sqlite3

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .context import ApiError

FILE_LIMIT = 20 * 1024 * 1024
REQUEST_LIMIT = FILE_LIMIT + 64 * 1024  # multipart 元数据


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message}, status, headers={"Cache-Control": "no-store"}
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def business_error(_: Request, exc: ApiError):
        return error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_: Request, exc: RequestValidationError):
        # 不回显请求体、文件内容或校验框架的内部字段。
        return error(422, "INVALID_INPUT", "请检查必填项、字段长度和数据格式。")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        if exc.status_code == 413:
            return error(413, "FILE_TOO_LARGE", "文件不能超过 20 MiB。")
        if exc.status_code in (404, 405):
            return error(exc.status_code, "NOT_FOUND", "请求的资源或操作不存在。")
        return error(exc.status_code, "BAD_REQUEST", "请求无法处理，请检查格式后重试。")

    @app.exception_handler(sqlite3.Error)
    async def storage_error(_: Request, exc: sqlite3.Error):
        return error(503, "STORAGE_UNAVAILABLE", "数据暂时无法读取或保存，请重试。")


def _wechat_devtools(headers: Headers, scheme: str) -> bool:
    """Recognize the IDE's loopback and HTTPS request contexts without enabling CORS.

    This only distinguishes a request context. It grants neither a session nor a role.
    """
    if (
        headers.getlist("x-mp-client") != ["miniprogram"]
        or headers.getlist("origin")
        or len(headers.getlist("referer")) != 1
    ):
        return False
    app_id = os.environ.get("MP_WECHAT_APP_ID", "")
    if not re.fullmatch(r"wx[0-9a-fA-F]{16}", app_id):
        return False
    base = f"https://servicewechat.com/{app_id}/"
    site = headers.getlist("sec-fetch-site")
    if site == ["same-site"]:
        return headers["referer"].startswith(base)
    # The IDE marks requests to a remote HTTPS API as cross-site. A browser
    # making a cross-origin fetch would send Origin and require a preflight.
    return (
        scheme == "https"
        and site == ["cross-site"]
        and headers.getlist("sec-fetch-mode") == ["cors"]
        and headers["referer"] == base + "devtools/page-frame.html"
        and len(headers.getlist("user-agent")) == 1
        and "wechatdevtools" in headers["user-agent"].lower()
    )


class ApiBoundary:
    """使用 ASGI 接口，避免截断后续的导师事件流。"""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        private = scope["path"].startswith("/api/")
        if private:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            site = headers.get("sec-fetch-site", "none")
            expected = f"{scope['scheme']}://{headers.get('host', '')}".lower()
            if (
                (site not in ("none", "same-origin") and not _wechat_devtools(headers, scope["scheme"]))
                or len(headers.getlist("sec-fetch-site")) > 1
                or len(headers.getlist("origin")) > 1
                or (origin is not None and origin.lower() != expected)
            ):
                return await error(403, "ORIGIN_DENIED", "请从当前站点发起请求。")(scope, receive, send)
            length = headers.get("content-length")
            if length and (not length.isdecimal() or len(length) > 12 or int(length) > REQUEST_LIMIT):
                return await error(413, "FILE_TOO_LARGE", "文件不能超过 20 MiB。")(scope, receive, send)
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if private and received > REQUEST_LIMIT:
                raise HTTPException(status_code=413)
            return message

        async def response_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                headers["X-Frame-Options"] = "SAMEORIGIN"
                if private:
                    headers["Cache-Control"] = "private, no-store"
                if scope["scheme"] == "https":
                    headers["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        await self.app(scope, limited_receive, response_headers)
