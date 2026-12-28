"""使用合成输入运行本机实测。不读取生产凭据，不向远程发送任何内容。"""

import argparse
import json
from time import monotonic

from contracts.materials import Original
from learning.library import create_engine, resolve_reference
from learning.providers.chat import Chat
from learning.providers.embedding import LocalEncoder, ModelEncoder
from learning.providers.ocr import Tesseract
from learning.providers.remote import Endpoint
from tools.make_handouts import make_pdf

from .fixture_db import ROOT, connect, register
from .test_extraction import pdf, scan_pdf


def probe_materials(use_bge: bool):
    encoder = (
        ModelEncoder(Endpoint("http://127.0.0.1:18089/v1/embeddings"), "bge-small-zh-v1.5")
        if use_bge
        else LocalEncoder()
    )
    engine = create_engine(encoder=encoder)
    db = connect()
    sample = json.loads((ROOT / "fixtures/m1.json").read_text(encoding="utf-8"))
    print("向量编码器", encoder.name)
    for i, doc in enumerate(sample["documents"]):
        source = Original(
            doc["libraryId"],
            doc["documentId"],
            doc["versionId"],
            "lecture.pdf",
            "application/pdf",
            make_pdf(doc["page"], doc["text"]),
        )
        parsed = engine.prepare(source)
        assert parsed.status == "READY", parsed.code
        register(db, source, parsed)
        db.execute("PRAGMA query_only=ON")
        start = monotonic()
        result = engine.search(db, "scheduler", ["v1", "v3"])
        ms = round(1000 * (monotonic() - start), 1)
        assert result["method"] == "VECTOR" and len(result["hits"]) == 1
        hit = result["hits"][0]
        assert (hit["versionId"], hit["page"]) == (("v1", 8) if i == 0 else ("v3", 10))
        assert not engine.search(db, "volcano", ["v1", "v3"])["hits"]
        if i == 0:
            prior = hit
        print(f"第 {i + 1} 份入库，命中 {hit['versionId']} 第 {hit['page']} 页，{ms} ms，无关问题未命中")
        db.execute("PRAGMA query_only=OFF")
    resolved = resolve_reference(db, prior, ["v1"], historical=True)
    assert resolved["historical"] and resolved["page"] == 8
    print("旧引用回看第 8 页")
    db.close()


def probe_ocr():
    engine = create_engine(encoder=LocalEncoder(), ocr=Tesseract())
    image = scan_pdf()
    assert engine.prepare(pdf(image)).status == "NEEDS_OCR"
    start = monotonic()
    value = engine.prepare(pdf(image, allow_ocr=True))
    assert value.status == "READY" and "scheduler" in value.chunks[0].text.casefold(), value.code
    print(f"Tesseract 识别合成页成功，{1000 * (monotonic() - start):.1f} ms")


def probe_chat():
    chat = Chat(Endpoint("http://127.0.0.1:18088/v1/chat/completions"), "qwen3-4b-instruct-2507")
    start = monotonic()
    obj = json.loads(
        chat.complete(
            [{"role": "user", "content": '以 JSON 输出 3 加 5 的和。示例结构 {"sum":0}'}], as_json=True
        )
    )
    assert obj["sum"] == 8
    print(f"Qwen JSON 结构与数值通过，{1000 * (monotonic() - start):.1f} ms")
    start = monotonic()
    stream = chat.stream([{"role": "user", "content": "请用一句中文说明操作系统的进程调度，限 40 字。"}])
    first = next(token for token in stream if token.strip())
    first_ms = 1000 * (monotonic() - start)
    answer = first + "".join(stream)
    assert "进程" in answer or "调度" in answer
    print(
        f"Qwen SSE 首字 {first_ms:.1f} ms，完成 {1000 * (monotonic() - start):.1f} ms，共 {len(answer)} 字符"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bge", action="store_true", help="使用本机 18089 的 BGE")
    parser.add_argument("--qwen", action="store_true", help="另测本机 18088 的 Qwen")
    parser.add_argument("--tesseract", action="store_true", help="另测本机 Tesseract chi_sim+eng")
    args = parser.parse_args()
    probe_materials(args.bge)
    if args.qwen:
        probe_chat()
    if args.tesseract:
        probe_ocr()
