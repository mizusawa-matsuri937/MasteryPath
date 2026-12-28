import base64
import hashlib
import io
import json

import httpx
import numpy as np
import pytest
from PIL import Image, PngImagePlugin

from learning.providers.chat import Chat
from learning.providers.embedding import LocalEncoder, ModelEncoder
from learning.providers.ocr import HttpOcr
from learning.providers.remote import Endpoint, ProviderError, deidentify


def service(handler, url="http://127.0.0.1/v1/chat/completions", *, remote=False):
    return Endpoint(url, "synthetic" if remote else "", remote, httpx.MockTransport(handler))


def test_chat_deepseek_does_not_leak_unneeded_fields_or_prompt_pii():
    def handle(request):
        assert request.headers["Authorization"] == "Bearer synthetic"
        body = json.loads(request.read())
        assert body["messages"] == [{"role": "user", "content": "[已隐去]，请返回 JSON"}]
        assert body["response_format"] == {"type": "json_object"}
        assert body["thinking"] == {"type": "disabled"}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}]})

    endpoint = service(handle, "https://api.deepseek.com/chat/completions", remote=True)
    client = Chat(endpoint, "deepseek-flash")
    assert "synthetic" not in repr(endpoint)
    messages = [{"role": "user", "content": "姓名：示例同学，请返回 JSON", "learnerId": "unused"}]
    assert json.loads(client.complete(messages, as_json=True)) == {"ok": True}


@pytest.mark.parametrize("content", [" ", "", "[]", "未按要求响应"])
def test_json_empty_or_malformed(content):
    chat = Chat(
        service(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": content}}]})),
        "local",
    )
    with pytest.raises(ProviderError, match="INVALID_RESPONSE"):
        chat.complete([{"role": "user", "content": "用 JSON 回答"}], as_json=True)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/chat",
        "http://localhost.example.invalid/chat",
        "file:///tmp/invalid",
        "https://name@localhost/service",
        "https://example.invalid?auth=missing",
        "http://localhost:bad/endpoint",
        "http://localhost\\@example.invalid/service",
    ],
)
def test_illegal_or_nonlocal_endpoint_is_blocked_before_request(url):
    endpoint = service(lambda _: pytest.fail("unexpected request"), url)
    with pytest.raises(ProviderError):
        endpoint.post({}, 0.1)


def test_remote_needs_https_even_when_enabled():
    endpoint = service(lambda _: pytest.fail(), "http://example.invalid/chat", remote=True)
    with pytest.raises(ProviderError, match="REMOTE_DISABLED"):
        endpoint.post({}, 1)


def test_private_fields_removed_and_unsafe_input_stops_external_call():
    text = deidentify("合成样例 13800000000，test@example.invalid，110000199912319999，学号:ABC。")
    assert text.count("[已隐去]") == 4 and "ABC" not in text
    for unsafe in ("我叫测试同学", "学号未清理", "密码=sample", "https://app.invalid/?secret=bad"):
        chat = Chat(service(lambda _: pytest.fail(), "https://example.invalid", remote=True), "example")
        with pytest.raises(ProviderError, match="UNSAFE_INPUT"):
            chat.complete([{"role": "user", "content": unsafe}])


def test_sse_stream_requires_completion_and_never_returns_reasoning():
    body = (
        ": comment\n\n"
        'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
        'data: {"choices":[{"delta":{"reasoning_content":"private"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"就绪"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"队列"}}]}\n\n'
    )
    prompt = [{"role": "user", "content": "如何调度？"}]

    def handle(request):
        assert "authorization" not in request.headers
        assert "thinking" not in json.loads(request.read())
        return httpx.Response(200, text=body)

    chat = Chat(service(handle), "local")
    chunks = chat.stream(prompt)
    assert next(chunks) == "就绪"
    assert next(chunks) == "队列"
    with pytest.raises(ProviderError, match="STREAM_INTERRUPTED"):
        next(chunks)
    body += "data: [DONE]\n\n"
    assert "".join(chat.stream(prompt)) == "就绪队列"


def test_timeout_and_error_payload_not_echoed():
    def fail(_):
        raise httpx.ReadTimeout("remote private information")

    with pytest.raises(ProviderError, match="^PROVIDER_TIMEOUT$"):
        Chat(service(fail), "local").complete([{"role": "user", "content": "test"}])
    with pytest.raises(ProviderError, match="^PROVIDER_UNAVAILABLE$"):
        service(lambda _: httpx.Response(403, text="private")).post({}, 1)


def test_dense_vectors_aggregate_segments_in_source_order():
    def handle(request):
        inputs = json.loads(request.read())["input"]
        assert list(map(len, inputs)) == [400, 300, 10]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0, 1]},
                    {"index": 2, "embedding": [1, 1]},
                    {"index": 0, "embedding": [1, 0]},
                ]
            },
        )

    encoder = ModelEncoder(service(handle), "synthetic-encoder")
    first, second = encoder.encode(["学" * 700, "习" * 10])
    assert np.allclose(first, [0.8, 0.6])
    assert np.allclose(second, np.ones(2) / np.sqrt(2))


@pytest.mark.parametrize(
    "data",
    [
        [],
        [{"index": 1, "embedding": [1.0]}],
        [{"index": 0, "embedding": [0.0]}],
        [{"index": 0, "embedding": ["NaN"]}],
        [{"index": 0, "embedding": [[1]]}],
        [{"index": 0, "embedding": [1]}] * 2,
    ],
)
def test_bad_vectors_cannot_replace_live_versions(data):
    encoder = ModelEncoder(service(lambda _: httpx.Response(200, json={"data": data})), "example")
    with pytest.raises(ProviderError, match="INVALID_VECTOR"):
        encoder.encode(["test"])


def test_local_vector_is_stable():
    samples = ["调度器", "scheduler", "∮"]
    for first, second in zip(LocalEncoder().encode(samples), LocalEncoder().encode(samples)):
        assert np.isclose(np.linalg.norm(first), 1)
        assert first.tobytes() == second.tobytes()


def test_ocr_review_gate_and_scrubbed_metadata(tmp_path):
    buffer = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "private")
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG", pnginfo=meta)
    image = buffer.getvalue()

    def handle(request):
        sent = base64.b64decode(json.loads(request.read())["image"])
        assert b"private" not in sent
        return httpx.Response(200, json={"text": "  示例题目  "})

    endpoint = service(handle, "https://example.invalid/ocr", remote=True)
    approved = tmp_path / "approved"
    ocr = HttpOcr(endpoint, str(approved))
    with pytest.raises(ProviderError, match="OCR_NOT_REVIEWED"):
        ocr.read(image)
    approved.write_text(hashlib.sha256(image).hexdigest() + "\n")
    assert ocr.read(image) == "示例题目"
    with pytest.raises(ProviderError, match="OCR_NOT_REVIEWED"):
        ocr.read(image + b"2")


@pytest.mark.parametrize(
    "text",
    [
        "微信ID：TEST_SYNTH_ALIAS",
        "QQ号：TEST_SYNTH_ALIAS",
        "联系QQ 1234567",
        "学   号:TEST_SYNTH_ALIAS",
        "微 信 I D:TEST_SYNTH_ALIAS",
        "Q\u200bQ 号 1234567",
        "ＱＱ：TEST_SYNTH_ALIAS",
        "微信账号:TEST_SYNTH_ALIAS",
        "wechat id TEST_SYNTH_ALIAS",
        "学 籍 号 TEST_SYNTH_ALIAS",
    ],
)
def test_direct_and_full_document_identity_variants(text):
    from learning.providers.remote import safe_for_chunk_export

    assert not safe_for_chunk_export([text])
    captured = []

    def transport(request):
        captured.append(request.read().decode())
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    chat = Chat(service(transport, "https://example.invalid/chat", remote=True), "test")
    try:
        chat.complete([{"role": "user", "content": text}])
    except ProviderError as exc:
        assert exc.code == "UNSAFE_INPUT"
    assert not any("TEST_SYNTH_ALIAS" in body or "1234567" in body for body in captured)
