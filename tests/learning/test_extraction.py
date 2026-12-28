import io
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter

from contracts.materials import Original
from learning.library import create_engine
from learning.providers.embedding import LocalEncoder, ModelEncoder
from learning.providers.remote import Endpoint, ProviderError
from tools.make_handouts import make_pdf

ROOT = Path(__file__).resolve().parents[2]
BASE = Original("lib", "doc", "v1", "source.txt", "text/plain", b"abc")
ENGINE = create_engine(encoder=LocalEncoder())


def scan_pdf() -> bytes:
    image = Image.new("RGB", (820, 180), "white")
    ImageDraw.Draw(image).text(
        (32, 45), "Scheduler selects a task", font=ImageFont.load_default(size=54), fill="black"
    )
    target = io.BytesIO()
    image.save(target, format="PDF", resolution=160)
    return target.getvalue()


def pdf(data: bytes, **kwargs) -> Original:
    return replace(BASE, filename="source.pdf", media_type="application/pdf", content=data, **kwargs)


def test_markdown_and_plain_location_and_encoding():
    for name, last in [("example.md", 4), ("example.txt", 1)]:
        result = ENGINE.prepare(
            replace(BASE, filename=name, content=(ROOT / "fixtures" / name).read_bytes())
        )
        assert result.status == "READY"
        first = result.chunks[0]
        assert first.paragraph == 1 and first.end_paragraph == last and not first.page
        assert "调度" in first.text
        assert first.encoder == LocalEncoder.name and first.vector and first.remote_safe
    utf16 = ENGINE.prepare(replace(BASE, content="第一段\r\n\r\n第二段".encode("utf-16")))
    assert utf16.chunks[0].text == "第一段\n\n第二段"


def test_default_overlap_and_fragment_positions():
    source = "名" * 800 + "\n\n" + "新" * 920
    result = ENGINE.prepare(replace(BASE, content=source.encode()))
    first, mid, last = result.chunks
    assert first.text == source[:800] and mid.text == source[720:1520] and last.text == source[1440:]
    assert first.text[-80:] == mid.text[:80] and mid.text[-80:] == last.text[:80]
    assert [(c.paragraph, c.end_paragraph) for c in result.chunks] == [(1, 1), (1, 2), (2, 2)]
    assert len({c.chunk_id for c in result.chunks}) == 3


@pytest.mark.parametrize(
    "value,code",
    [
        (replace(BASE, content=b""), "INVALID_SIZE"),
        (replace(BASE, content=b"   "), "EMPTY_DOCUMENT"),
        (replace(BASE, content=b"\x00binary"), "INVALID_TEXT"),
        (replace(BASE, content=b"\xff\x89\x12"), "TEXT_ENCODING"),
        (replace(BASE, filename="sample.xls"), "UNSUPPORTED_TYPE"),
        (replace(BASE, content=make_pdf(1, "foo")), "INVALID_TEXT"),
        (replace(BASE, chunk_size=80), "INVALID_CHUNK_CONFIG"),
        (pdf(b"%PDF-corrupt"), "PARSE_FAILED"),
        (pdf(b"%PDF-1.7\ninvalid\n%%EOF"), "PARSE_FAILED"),
    ],
)
def test_invalid_document(value, code):
    parsed = ENGINE.prepare(value)
    assert parsed.status == "FAILED" and parsed.code == code and parsed.message and not parsed.chunks


@pytest.mark.parametrize("password", ["synthetic", ""])
def test_reject_encrypted_pdf(password):
    writer = PdfWriter()
    writer.add_page(PdfReader(io.BytesIO(make_pdf(1, "sample"))).pages[0])
    writer.encrypt(password)
    target = io.BytesIO()
    writer.write(target)
    parsed = ENGINE.prepare(pdf(target.getvalue()))
    assert parsed.status == "FAILED" and parsed.code == "PDF_ENCRYPTED"


def test_scanned_page_requires_confirmation_then_ocr_failure_is_explicit():
    class FailingOcr:
        calls = 0

        def read(self, image, timeout):
            self.calls += 1
            assert image.startswith(b"\x89PNG") and timeout <= 5
            raise ProviderError("OCR_TIMEOUT")

    ocr = FailingOcr()
    engine = create_engine(encoder=LocalEncoder(), ocr=ocr)
    source = pdf(scan_pdf())
    pending = engine.prepare(source)
    assert pending.status == "NEEDS_OCR" and pending.code == "OCR_REQUIRED" and ocr.calls == 0
    failed = engine.prepare(replace(source, allow_ocr=True))
    assert failed.status == "FAILED" and failed.code == "OCR_TIMEOUT" and ocr.calls == 1


def test_mixed_pdf_does_not_silently_drop_scanned_page():
    writer = PdfWriter()
    for data in (make_pdf(1, "first page"), scan_pdf()):
        writer.add_page(PdfReader(io.BytesIO(data)).pages[0])
    buffer = io.BytesIO()
    writer.write(buffer)

    class Stub:
        def read(self, image, timeout):
            return "OCR second page"

    engine = create_engine(encoder=LocalEncoder(), ocr=Stub())
    original = pdf(buffer.getvalue())
    assert engine.prepare(original).status == "NEEDS_OCR"
    result = engine.prepare(replace(original, allow_ocr=True))
    assert [(c.text, c.page) for c in result.chunks] == [("first page", 1), ("OCR second page", 2)]


def external_no_send():
    endpoint = Endpoint(
        "https://example.invalid/embeddings",
        "synthetic",
        True,
        httpx.MockTransport(lambda _: pytest.fail("未脱敏资料不能外发")),
    )
    return create_engine(encoder=ModelEncoder(endpoint, "synthetic"))


@pytest.mark.parametrize(
    "content,size,overlap",
    [
        ("教" * 717 + "姓名：EXAMPLE_ALIAS\n" + "学" * 170, 800, 80),
        ("教" * 793 + "学号：EXAMPLE_ALIAS\n" + "学" * 172, 800, 80),
        ("标记\n姓名：EXAMPLE_ALIAS\n+" + "学" * 30, 6, 0),
        ("材料\n我叫示例，请解释", 800, 80),
        ("教" * 91 + "姓名：EXAMPLE_ALIAS\n" + "学" * 30, 100, 6),
        ("test@examp\nle.invalid", 5, 1),
    ],
)
def test_identity_must_be_checked_before_chunking(content, size, overlap):
    original = replace(BASE, content=content.encode(), chunk_size=size, overlap=overlap)
    parsed = external_no_send().prepare(original)
    assert (parsed.status, parsed.code) == ("PENDING_INDEX", "UNSAFE_INPUT")
    assert parsed.chunks and all(not c.remote_safe and not c.vector for c in parsed.chunks)
    local = ENGINE.prepare(original)
    assert local.status == "READY" and all(not c.remote_safe for c in local.chunks)


def test_identity_split_across_pdf_pages_disables_all_remote_chunks():
    writer = PdfWriter()
    for text in ["Introduction", "student i", "d: EXAMPLE_ALIAS"]:
        writer.add_page(PdfReader(io.BytesIO(make_pdf(1, text))).pages[0])
    buffer = io.BytesIO()
    writer.write(buffer)
    original = pdf(buffer.getvalue())
    result = external_no_send().prepare(original)
    assert result.code == "UNSAFE_INPUT" and len(result.chunks) == 3
    assert not any(c.remote_safe for c in ENGINE.prepare(original).chunks)
