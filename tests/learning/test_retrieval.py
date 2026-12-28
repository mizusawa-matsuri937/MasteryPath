import json
import sqlite3
from dataclasses import replace
from threading import Event
from time import monotonic

import numpy as np
import pytest

from contracts.materials import Original
from learning.library import create_engine, resolve_reference, verify_markers
from learning.library.retrieval import search
from learning.providers.embedding import LocalEncoder
from learning.providers.remote import ProviderError
from tools.make_handouts import make_pdf

from .fixture_db import ROOT, connect, register

ENGINE = create_engine(encoder=LocalEncoder())
BASE = Original("lib-a", "doc-a", "v1", "sample.txt", "text/plain", b"Lower latency scheduler")
SAMPLE = json.loads((ROOT / "fixtures/m1.json").read_text(encoding="utf-8"))


@pytest.fixture
def db():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def add_handout(db, index, engine=ENGINE):
    doc = SAMPLE["documents"][index]
    original = Original(
        doc["libraryId"],
        doc["documentId"],
        doc["versionId"],
        "lecture.pdf",
        "application/pdf",
        make_pdf(doc["page"], doc["text"]),
    )
    parsed = engine.prepare(original)
    assert parsed.status == "READY"
    register(db, original, parsed)
    return original


class Broken(LocalEncoder):
    def encode(self, texts, timeout):
        raise ProviderError("PROVIDER_UNAVAILABLE")


def test_real_pdf_replacement_scope_keyword_and_reference_recheck(db):
    add_handout(db, 0)
    old = ENGINE.search(db, "scheduler", ["v1"])["hits"][0]
    assert old["page"] == 8 and old["versionId"] == "v1"
    add_handout(db, 1)
    add_handout(db, 2)
    db.execute("PRAGMA query_only=ON")
    result = ENGINE.search(db, "scheduler", ["v1", "v3", "v3"])
    assert result["method"] == "VECTOR"
    assert [(h["libraryId"], h["versionId"], h["page"]) for h in result["hits"]] == [("lib-a", "v3", 10)]
    assert ENGINE.search(db, "scheduler", [])["hits"] == []
    assert ENGINE.search(db, "scheduler", ["v1"])["hits"] == []
    assert ENGINE.search(db, "volcano", ["v3"])["hits"] == []
    failure = create_engine(encoder=Broken())
    assert failure.search(db, "scheduler", ["v1", "v3"]) == {"method": "KEYWORD", "hits": result["hits"]}
    assert failure.search(db, "volcano", ["v3"]) == SAMPLE["retrieval"]["empty"]
    assert not resolve_reference(db, old, ["v1"])
    historical = resolve_reference(db, old, ["v1"], historical=True)
    assert historical["historical"] and historical["page"] == 8 and historical["name"] == "lecture.pdf"
    assert not resolve_reference(db, old, [], historical=True)
    assert not resolve_reference(db, {**old, "page": 10}, ["v1"], historical=True)
    db.execute("PRAGMA query_only=OFF")
    db.execute("DELETE FROM version_originals WHERE version_id='v1'")
    assert not resolve_reference(db, old, ["v1"], historical=True)


def test_unsupported_marker_forgery_archived_and_revoked_version(db):
    add_handout(db, 0)
    hits = ENGINE.search(db, "scheduler", ["v1"])["hits"]
    markers = verify_markers(db, hits, [1, 1, 2, 0, -1, "1", False], ["v1"])
    assert list(markers) == [1] and markers[1]["remoteSafe"] and not markers[1]["historical"]
    for key in ("chunkId", "documentId", "versionId", "text", "page", "libraryId"):
        fake = {**hits[0], key: "fake"}
        assert not verify_markers(db, [fake], [1], ["v1"])
    assert not verify_markers(db, hits, [1], [])
    add_handout(db, 1)
    assert not verify_markers(db, hits, [1], ["v1", "v3"])


def test_pending_preserves_text_and_old_index_then_recovery_updates_once(db):
    register(db, BASE, ENGINE.prepare(BASE))
    candidate = replace(BASE, version_id="v2", content=b"New scheduler")
    failed = create_engine(encoder=Broken()).prepare(candidate)
    assert failed.status == "PENDING_INDEX" and failed.chunks[0].text == "New scheduler"
    register(db, candidate, failed)
    assert db.execute("SELECT text,vector,live FROM chunks WHERE version_id='v2'").fetchone()[:] == (
        "New scheduler",
        None,
        0,
    )
    assert [h["versionId"] for h in ENGINE.search(db, "scheduler", ["v1", "v2"])["hits"]] == ["v1"]
    assert not ENGINE.pending_chunks(db, "v1")
    pending = ENGINE.pending_chunks(db, "v2")
    assert pending == failed.chunks
    register(db, candidate, ENGINE.rebuild(pending))
    assert not ENGINE.pending_chunks(db, "v2")
    assert db.execute("SELECT count(*) FROM chunks WHERE version_id='v2'").fetchone()[0] == 1
    assert [h["versionId"] for h in ENGINE.search(db, "scheduler", ["v1", "v2"])["hits"]] == ["v2"]
    db.execute("INSERT INTO chunk_fts(chunk_fts) VALUES('rebuild')")
    assert (
        db.execute("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH 'scheduler'").fetchone()[0] == 1
    )
    db.execute("UPDATE document_versions SET status='ARCHIVED' WHERE id='v2'")
    assert (
        db.execute("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH 'scheduler'").fetchone()[0] == 0
    )
    assert ENGINE.search(db, "scheduler", ["v1", "v2"])["hits"] == []


def test_wrong_document_late_candidate_and_rollback_do_not_change_visible_data(db):
    register(db, BASE, ENGINE.prepare(BASE))
    late = replace(BASE, version_id="v2", content=b"Late scheduler")
    register(db, late, create_engine(encoder=Broken()).prepare(late))
    live = replace(BASE, version_id="v3", content=b"Current scheduler")
    register(db, live, ENGINE.prepare(live))
    for wrong in (late, replace(live, library_id="lib-b"), live):
        with pytest.raises(ValueError, match="候选"), db:
            db.execute("BEGIN IMMEDIATE")
            ENGINE.store(db, wrong, ENGINE.prepare(wrong))
    with pytest.raises(RuntimeError):
        ENGINE.store(db, live, ENGINE.prepare(live))
    db.execute("BEGIN IMMEDIATE")
    db.execute("UPDATE document_versions SET status='ARCHIVED' WHERE id='v3'")
    db.rollback()
    assert [h["text"] for h in ENGINE.search(db, "scheduler", ["v1", "v2", "v3"])["hits"]] == [
        "Current scheduler"
    ]


def test_restart_vacuum_and_remove_are_consistent(tmp_path):
    path = tmp_path / "materials.sqlite3"
    db = connect(path)
    register(db, BASE, ENGINE.prepare(BASE))
    db.execute("VACUUM")
    db.close()
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    assert ENGINE.search(db, "scheduler", ["v1"])["hits"][0]["text"] == "Lower latency scheduler"
    db.execute("DELETE FROM document_versions WHERE id='v1'")
    assert db.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert (
        db.execute("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH 'scheduler'").fetchone()[0] == 0
    )
    db.close()


def test_single_chinese_character_keyword_and_size_limits(db):
    original = replace(BASE, content=("轮转调度，进程分配时间片。" * 500).encode())
    register(db, original, ENGINE.prepare(original))
    for q in ["调度", "调", "进程如何分配时间片？", "轮转"]:
        result = ENGINE.search(db, q, ["v1"], limit=90)
        assert result["method"] == "VECTOR" and len(result["hits"]) == 4
        assert len(ENGINE.search(db, q, ["v1"], limit=1)["hits"]) == 1
    long = replace(original, version_id="v2", chunk_size=1380)
    register(db, long, ENGINE.prepare(long))
    hits = ENGINE.search(db, "调度", ["v2"])["hits"]
    assert hits and sum(len(hit["text"]) for hit in hits) <= 4000
    assert ENGINE.search(db, '" OR * -- []', ["v2"])["hits"] == []


def test_timeout_reverts_to_same_scope_without_waiting_for_worker_or_reusing_expired_hit(db):
    register(db, BASE, ENGINE.prepare(BASE))
    foreign = replace(BASE, version_id="v4", library_id="lib-b", document_id="doc-b")
    register(db, foreign, ENGINE.prepare(foreign))
    gate = Event()

    class Slow(LocalEncoder):
        def encode(self, texts, timeout):
            gate.wait(1.5)
            return super().encode(texts)

    started = monotonic()
    try:
        result = search(db, Slow(), "scheduler", ["v1"], budget=0.03)
        assert monotonic() - started < 0.7
        assert result["method"] == "KEYWORD" and [h["versionId"] for h in result["hits"]] == ["v1"]
    finally:
        gate.set()


def test_empty_or_stale_acl_never_sends_query_to_model(db):
    class NoSend(LocalEncoder):
        def encode(self, texts, timeout):
            pytest.fail("没有授权材料时禁止调用")

    register(db, BASE, ENGINE.prepare(BASE))
    assert search(db, NoSend(), "query", [])["hits"] == []
    assert search(db, NoSend(), "query", ["unknown"])["hits"] == []
    db.execute("DELETE FROM version_originals")
    assert search(db, NoSend(), "query", ["v1"])["hits"] == []


def test_db_failure_is_not_an_empty_result(db):
    register(db, BASE, ENGINE.prepare(BASE))
    db.execute("DROP TABLE chunk_fts")
    assert ENGINE.search(db, "scheduler", ["v1"]) == SAMPLE["retrieval"]["error"]


def test_semantic_candidate_without_shared_words_and_encoder_mismatch(db):
    class Semantic:
        name = "semantic:test-v1"

        def encode(self, texts, timeout):
            return [
                np.asarray([1.0, 0.0] if t in {"scheduled", "调度"} else [0.0, 1.0], dtype="<f4")
                for t in texts
            ]

    engine = create_engine(encoder=Semantic())
    material = replace(BASE, content="调度".encode())
    register(db, material, engine.prepare(material))
    assert engine.search(db, "scheduled", ["v1"])["hits"][0]["text"] == "调度"
    assert not engine.search(db, "volcano", ["v1"])["hits"]
    assert ENGINE.search(db, "调度", ["v1"])["method"] == "KEYWORD"
    assert db.execute("SELECT count(*) FROM chunk_bands").fetchone()[0] == 8


def test_sensitive_local_file_cannot_be_passed_to_remote_llm_on_revisit(db):
    original = replace(BASE, content=("教" * 717 + "姓名：EXAMPLE_ALIAS\n" + "调度" * 160).encode())
    register(db, original, ENGINE.prepare(original))
    hits = ENGINE.search(db, "调度", ["v1"])["hits"]
    assert hits
    for hit in hits:
        assert resolve_reference(db, hit, ["v1"])["remoteSafe"] is False


def test_rebuild_keeps_coordinates_and_no_second_ocr():
    from tests.learning.test_extraction import pdf, scan_pdf

    class Ocr:
        calls = 0

        def read(self, image, timeout):
            self.calls += 1
            return "scheduler"

    ocr = Ocr()
    source = pdf(scan_pdf(), allow_ocr=True)
    failed = create_engine(encoder=Broken(), ocr=ocr).prepare(source)
    assert failed.status == "PENDING_INDEX" and ocr.calls == 1
    recovered = create_engine(encoder=LocalEncoder(), ocr=ocr).rebuild(failed.chunks)
    assert recovered.status == "READY" and recovered.chunks[0].vector and ocr.calls == 1
    assert recovered.chunks[0].chunk_id == failed.chunks[0].chunk_id and recovered.chunks[0].page == 1
    assert ENGINE.rebuild([]).status == "FAILED"


def test_rebuild_rechecks_whole_source_privacy_flag():
    from tests.learning.test_extraction import external_no_send

    source = replace(BASE, content=("教" * 717 + "姓名：EXAMPLE_ALIAS\n" + "学" * 170).encode())
    failed = create_engine(encoder=Broken()).prepare(source)
    assert failed.status == "PENDING_INDEX"
    retried = external_no_send().rebuild(failed.chunks)
    assert retried.status == "PENDING_INDEX" and retried.code == "UNSAFE_INPUT"


def test_large_semantic_collection_uses_buckets_and_limits_candidates(db):
    class Semantic:
        name = "semantic:test-v1"

        def encode(self, texts, timeout):
            return [
                np.asarray([1.0, 0.0] if t in {"scheduled", "调度"} else [0.0, 1.0], dtype="<f4")
                for t in texts
            ]

    engine = create_engine(encoder=Semantic())
    source = replace(BASE, content=("进程" * 400 + "调度").encode(), chunk_size=2, overlap=0)
    register(db, source, engine.prepare(source))
    hits = engine.search(db, "scheduled", ["v1"])
    assert hits["method"] == "VECTOR" and [h["text"] for h in hits["hits"]] == ["调度"]


def test_single_chunk_cannot_exceed_query_budget(db):
    content = ("进程调度，" + "甲" * 4200).encode()
    too_long = replace(BASE, content=content, chunk_size=5000)
    rejected = ENGINE.prepare(too_long)
    assert rejected.status == "FAILED" and rejected.code == "INVALID_CHUNK_CONFIG"
    exact = replace(too_long, chunk_size=4000)
    register(db, exact, ENGINE.prepare(exact))
    hits = ENGINE.search(db, "进程调度", ["v1"])["hits"]
    assert len(hits) == 1 and len(hits[0]["text"]) == 4000
