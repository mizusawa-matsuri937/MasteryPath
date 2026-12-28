"""将原件切为可追踪的片段。PDF 不跨页，文本保留空行分段和首末段号。"""

import io
import math
import re
from bisect import bisect_right
from dataclasses import replace
from pathlib import Path
from threading import Lock
from uuid import uuid4

import pypdfium2 as pdfium
from pypdfium2 import raw

from contracts.materials import Chunk, Original, Parsed
from learning.providers.embedding import Encoder, ModelEncoder
from learning.providers.ocr import Ocr, create_ocr
from learning.providers.remote import ProviderError, safe_for_chunk_export

# PDFium 不是线程安全的，只在读取页面或渲染时持锁，不在网络或 OCR 期间占用。
_PDF_LOCK = Lock()
_MAX_CHUNKS = 50_000
_MAX_PAGES = 2_000
_MAX_CHARS = 20 * 1024 * 1024
_PARAGRAPH = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)*")


class ParseFailure(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(code)


def _text(data: bytes) -> str:
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        value = data.decode(encoding)
    except UnicodeDecodeError:
        raise ParseFailure("TEXT_ENCODING", "无法解码正文，请另存为 UTF-8 后重传。") from None
    if value.lstrip().startswith("%PDF-") or re.search(r"[\x00-\x08\x0e-\x1f]", value):
        raise ParseFailure("INVALID_TEXT", "文件内容不符合文本格式，请检查后重传。")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _add_chunks(
    output: list[Chunk], text: str, original: Original, page: int | None, safe: bool
) -> None:
    text = text.strip()
    if not text:
        return
    starts = [0] if page else [0] + [m.end() for m in _PARAGRAPH.finditer(text)]
    start = 0
    while start < len(text):
        end = min(start + original.chunk_size, len(text))
        raw_text = text[start:end]
        if raw_text.strip():
            if len(output) >= _MAX_CHUNKS:
                raise ParseFailure("TOO_MANY_CHUNKS", "片段过多，请拆分资料或调整分段参数。")
            first = start + len(raw_text) - len(raw_text.lstrip())
            last = start + len(raw_text.rstrip()) - 1
            output.append(
                Chunk(
                    remote_safe=safe,
                    chunk_id=uuid4().hex,
                    text=raw_text,
                    page=page,
                    paragraph=None if page else bisect_right(starts, first),
                    end_paragraph=None if page else bisect_right(starts, last),
                )
            )
        if end == len(text):
            break
        start = end - original.overlap


def _read_page(doc: pdfium.PdfDocument, index: int, allow_ocr: bool) -> tuple[str, bytes | None]:
    page = doc[index]
    try:
        textpage = page.get_textpage()
        try:
            if textpage.count_chars() > _MAX_CHARS:
                raise ParseFailure("PDF_TOO_LARGE", "提取的文字过多，请分册后重传。")
            text = textpage.get_text_bounded().strip()
        finally:
            textpage.close()
        if text or not next(page.get_objects(), None):
            return text, None
        if not allow_ocr:
            raise ParseFailure("OCR_REQUIRED", f"第 {index + 1} 页为扫描内容，请确认是否识别。")
        width, height = page.get_size()
        if min(width, height) <= 0 or not math.isfinite(width + height):
            raise ParseFailure("PARSE_FAILED", "PDF 页尺寸无效，请检查后重传。")
        bitmap = page.render(scale=min(2.5, 3200 / max(width, height)))
        try:
            buffer = io.BytesIO()
            bitmap.to_pil().save(buffer, format="PNG")
            return "", buffer.getvalue()
        finally:
            bitmap.close()
    finally:
        page.close()


def _pdf_pages(original: Original, ocr: Ocr | None) -> list[str]:
    if not original.content.startswith(b"%PDF-") or b"%%EOF" not in original.content[-4096:]:
        raise ParseFailure("PARSE_FAILED", "PDF 已损坏或文件不完整，请重新上传。")
    result: list[str] = []
    encrypted = ParseFailure("PDF_ENCRYPTED", "不支持加密 PDF，请移除密码保护后重传。")
    doc = None
    try:
        with _PDF_LOCK:
            doc = pdfium.PdfDocument(original.content)
            if raw.FPDF_GetSecurityHandlerRevision(doc) >= 0:
                raise encrypted
            total = len(doc)
            if total > _MAX_PAGES:
                raise ParseFailure("PDF_TOO_LARGE", "PDF 超过 2,000 页，请分册后重传。")
        count = 0
        for i in range(total):
            with _PDF_LOCK:
                text, scan = _read_page(doc, i, original.allow_ocr)
            if scan:
                try:
                    text = (ocr or create_ocr()).read(scan, timeout=5)
                    if not text.strip():
                        raise ProviderError("OCR_FAILED")
                except ProviderError as exc:
                    message = {
                        "OCR_NOT_REVIEWED": "扫描内容尚未经脱敏核验，已阻止外发。",
                        "REMOTE_DISABLED": "云端识别未获授权，请联系管理员。",
                        "OCR_TIMEOUT": "识别超时，请稍后重传。",
                        "PROVIDER_TIMEOUT": "识别超时，请稍后重传。",
                    }.get(exc.code, "扫描内容识别失败，请重传清晰的资料。")
                    raise ParseFailure(exc.code, message) from None
            count += len(text)
            if count > _MAX_CHARS:
                raise ParseFailure("PDF_TOO_LARGE", "提取的文字过多，请分册后重传。")
            result.append(text)
    except pdfium.PdfiumError as exc:
        if exc.err_code in (raw.FPDF_ERR_PASSWORD, raw.FPDF_ERR_SECURITY):
            raise encrypted from None
        raise ParseFailure("PARSE_FAILED", "PDF 解析失败，请检查文件后重传。") from None
    except (ValueError, OverflowError, RuntimeError, OSError, IndexError):
        raise ParseFailure("PARSE_FAILED", "PDF 页面无效，请检查文件后重传。") from None
    finally:
        if doc is not None:
            with _PDF_LOCK:
                doc.close()
    return result


def extract(original: Original, ocr: Ocr | None) -> list[Chunk]:
    if not 0 <= original.overlap < original.chunk_size <= 4000:
        raise ParseFailure("INVALID_CHUNK_CONFIG", "分段长度须为 1～4,000 字符，重叠须非负且小于段长。")
    if not original.content or len(original.content) > _MAX_CHARS:
        raise ParseFailure("INVALID_SIZE", "请选择非空且不超过 20 MiB 的资料。")
    suffix = Path(original.filename).suffix.lower()
    if suffix == ".pdf":
        pages = _pdf_pages(original, ocr)
    elif suffix in {".txt", ".md", ".markdown"}:
        pages = [_text(original.content)]
    else:
        raise ParseFailure("UNSUPPORTED_TYPE", "请上传 Markdown、TXT 或 PDF。")
    safe = safe_for_chunk_export(pages)
    chunks: list[Chunk] = []
    for i, text in enumerate(pages, start=1):
        _add_chunks(chunks, text, original, i if suffix == ".pdf" else None, safe)
    if not chunks:
        raise ParseFailure("EMPTY_DOCUMENT", "未找到可读正文，请检查资料后重传。")
    return chunks


def prepare(original: Original, encoder: Encoder, ocr: Ocr | None) -> Parsed:
    try:
        chunks = extract(original, ocr)
    except ParseFailure as exc:
        status = "NEEDS_OCR" if exc.code == "OCR_REQUIRED" else "FAILED"
        return Parsed(status, code=exc.code, message=exc.message)

    return rebuild(chunks, encoder)


def rebuild(chunks: list[Chunk], encoder: Encoder) -> Parsed:
    if not chunks:
        return Parsed("FAILED", code="EMPTY_DOCUMENT", message="未找到可用正文，请重新上传。")
    try:
        if (
            isinstance(encoder, ModelEncoder)
            and not encoder.endpoint.local
            and not all(c.remote_safe for c in chunks)
        ):
            raise ProviderError("UNSAFE_INPUT")
        vectors = encoder.encode([chunk.text for chunk in chunks], timeout=15)
        encoded = [
            replace(chunk, vector=vector.astype("<f4", copy=False).tobytes(), encoder=encoder.name)
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
    except (ProviderError, OSError, RuntimeError, ValueError) as exc:
        code = getattr(exc, "code", "INDEX_UNAVAILABLE")
        message = "向量服务暂不可用，正文已保留，请稍后重试。"
        if code == "UNSAFE_INPUT":
            message = "资料可能含身份信息，已暂停向量外发。请脱敏后重传或改用本地索引。"
        return Parsed("PENDING_INDEX", chunks, code, message)
    return Parsed("READY", encoded)
