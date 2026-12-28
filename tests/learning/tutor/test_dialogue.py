import json
import sqlite3

import pytest

from learning.providers.remote import ProviderError
from learning.tutor import dialogue, records
from server.context import ApiError
from server.versions import archive, upload
from tools.make_handouts import make_pdf


def ask(lab, text="scheduler", **kwargs):
    result = lab.client.post("/tutor/ask", json={"scopeId": "p", "question": text, **kwargs})
    assert result.status_code == 200, result.text
    assert result.headers["content-type"].startswith("text/event-stream")
    return [
        (lines[0][7:], json.loads(lines[1][6:]))
        for lines in [entry.splitlines() for entry in result.text.strip().split("\n\n")]
    ]


def history(lab):
    return lab.client.get("/tutor/history?scopeId=p").json()["items"]


def add_pdf(lab):
    return upload(
        lab.session, "l", None, "lecture.pdf", make_pdf(8, "The scheduler selects a ready task."), False
    )


def test_stream_deltas_citation_and_done_recheck_original_and_access(lab):
    source = add_pdf(lab)
    events = ask(lab)
    assert (
        events[0][0] == "start"
        and events[0][1]["pointId"] == "pt"
        and events[0][1]["retrieval"] == "HIT"
    )
    assert [e[0] for e in events[-2:]] == ["citation", "done"]
    assert events[-1][1]["status"] == "COMPLETE"
    text = "".join(payload["text"] for event, payload in events if event == "delta")
    assert "[1]" in text and "[9]" not in text
    citation = events[-2][1]
    assert citation["name"] == "lecture.pdf" and citation["page"] == 8
    assert "text" not in citation and "remoteSafe" not in citation
    assert history(lab)[0]["text"] == text
    upload(
        lab.session,
        "l",
        source["documentId"],
        "lecture.pdf",
        make_pdf(10, "The scheduler selects a ready task."),
        False,
    )
    path = "/tutor/citations/" + citation["citationId"]
    old = lab.client.get(path).json()
    assert old["historical"] and old["page"] == 8 and "scheduler" in old["text"]
    assert ask(lab)[-2][1]["page"] == 10
    with pytest.raises(ApiError) as denied:
        records.citation(lab.other, citation["citationId"])
    assert denied.value.status == 410
    with lab.store.transaction(write=True) as db:
        db.execute("DELETE FROM scope_libraries")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM libraries WHERE id='l'")
        db.execute("DELETE FROM version_originals WHERE version_id=?", (source["versionId"],))
    assert lab.client.get(path).status_code == 410
    assert not history(lab)[0]["text"] and not history(lab)[0]["citations"]


def test_empty_and_failed_search_are_distinct(lab, monkeypatch):
    first = ask(lab)
    assert first[0][1]["retrieval"] == "EMPTY" and "资料库中未找到相关内容" in first[-1][1]["notice"]
    assert "未引用资料" in first[-1][1]["notice"]
    assert not any(e[0] == "citation" for e in first)

    def unavailable(*args):
        raise ApiError(503, "RETRIEVAL_UNAVAILABLE", "服务不可用")

    monkeypatch.setattr(dialogue.retrieval, "search", unavailable)
    failed = ask(lab)
    assert failed[0][1]["retrieval"] == "UNAVAILABLE" and "检索暂不可用" in failed[-1][1]["notice"]


def test_unverified_or_missing_marker_never_yields_fake_reference(lab):
    add_pdf(lab)
    lab.model.response = ["请参见[999]。"]
    events = ask(lab)
    assert events[0][1]["retrieval"] == "HIT"
    assert "未引用资料" in events[-1][1]["notice"] and not any(k == "citation" for k, _ in events)
    assert not history(lab)[0]["citations"]


def test_interruption_persists_original_and_allows_owner_retry(lab):
    lab.model.response = ["第一段", ProviderError("STREAM_INTERRUPTED")]
    events = ask(lab)
    assert events[-1][0] == "error" and events[-1][1]["status"] == "INCOMPLETE"
    assert events[-1][1]["code"] == "STREAM_INTERRUPTED"
    info = history(lab)[0]
    assert info["status"] == "INCOMPLETE" and info["question"] == "scheduler" and not info["text"]
    lab.model.response = ["重试答案。"]
    retry = ask(lab, retryOf=info["questionId"])
    assert retry[-1][0] == "done" and len(history(lab)) == 2
    assert history(lab)[1]["version"] == 2
    rejected = lab.client.post(
        "/tutor/ask", json={"scopeId": "p", "question": "other", "retryOf": info["questionId"]}
    )
    assert rejected.status_code == 403


def test_timeout_retries_once_and_degrades_only_to_authorized_snippets(lab):
    add_pdf(lab)
    lab.model.response = [ProviderError("PROVIDER_TIMEOUT")]
    events = ask(lab)
    assert len(lab.model.calls) == 2
    assert events[-1][1]["status"] == "DEGRADED"
    assert "scheduler" in events[1][1]["text"] and events[2][0] == "citation"
    events = ask(lab, "volcano")
    assert len(lab.model.calls) == 4
    assert events[-1][1]["status"] == "DEGRADED" and "暂时无法回答" in events[1][1]["text"]


def test_source_archived_mid_response_stops_stream_and_commit(lab):
    source = add_pdf(lab)

    def remove():
        with lab.store.transaction(write=True) as db:
            archive(db, "a", source["documentId"])

    lab.model.response = ["开始", remove, "禁止显示"]
    events = ask(lab)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "SOURCE_UNAVAILABLE"
    assert all("禁止显示" not in str(value) for _, value in events)
    assert history(lab)[0]["status"] == "INCOMPLETE"


def test_no_marker_material_stays_local_even_when_reused_indirectly(lab):
    source = upload(
        lab.session, "l", None, "sensitive.md", "姓名：SYNTHETIC_ALIAS\n进程调度示例".encode(), False
    )
    lab.model.response = ["本地资料提及 SYNTHETIC_ALIAS。"]
    ask(lab, "进程调度")
    lab.model.response = ["继续提及 SYNTHETIC_ALIAS。"]
    ask(lab, "volcano")
    assert "SYNTHETIC_ALIAS" in str(lab.model.calls[-1])
    lab.model.endpoint.local = False
    lab.model.response = ["通用回答。"]
    ask(lab, "进程调度")
    assert "SYNTHETIC_ALIAS" not in str(lab.model.calls[-1])
    with lab.store.transaction(write=True) as db:
        archive(db, "a", source["documentId"])
    lab.model.endpoint.local = True
    ask(lab, "进程调度")
    assert "SYNTHETIC_ALIAS" not in str(lab.model.calls[-1])
    with lab.store.transaction(write=True) as db:
        db.execute("DELETE FROM version_originals")
    assert all(not r["text"] for r in history(lab)[:2])


def test_context_40_entries_30_days_distinct_from_durable_history(lab):
    lab.model.response = ["简明答复"]
    for i in range(22):
        ask(lab, f"问题 {i}")
        lab.now += 7000
    previous = lab.model.calls[-1][1:-1]
    assert len(previous) == 40 and previous[0]["content"] == "问题 1"
    lab.now += 30 * 86_400_000
    ask(lab, "窗口后")
    assert len(lab.model.calls[-1]) == 2 and len(history(lab)) == 23


def test_unknown_source_fails_closed_and_input_validated(lab):
    for payload, status in [
        ({"assignmentId": "unknown"}, 403),
        ({"learnerId": "b"}, 422),
        ({"question": "\u200b"}, 422),
        ({"question": "x" * 2001}, 422),
    ]:
        request = {"scopeId": "p", "question": "how", **payload}
        assert lab.client.post("/tutor/ask", json=request).status_code == status
    assert not history(lab) and not lab.model.calls


def test_report_answer_uses_original_version(lab):
    done = ask(lab)[-1][1]
    item = lab.client.post("/feedback/report", json={"answerId": done["answerId"], "reason": "引用不清"})
    assert item.status_code == 201 and item.json()["version"] == done["answerId"]
    assert not item.json()["quarantined"]
    report_id = item.json()["id"]
    assert lab.client.post(f"/feedback/reports/{report_id}/review", json={}).status_code == 409
    lab.session = lab.other
    assert (
        lab.client.post(
            "/feedback/report", json={"answerId": done["answerId"], "reason": "误报"}
        ).status_code
        == 403
    )
    assert not lab.client.get("/feedback/reports").json()["items"]


@pytest.mark.parametrize(
    "operation,code",
    [
        ("DELETE FROM scope_libraries", "SOURCE_UNAVAILABLE"),
        ("UPDATE sessions SET expires_at=2 WHERE token_hash='s1'", "SESSION_REQUIRED"),
        ("UPDATE paths SET owner_id='b' WHERE id='p'", "ACCESS_DENIED"),
    ],
)
@pytest.mark.parametrize("last", ["后续片段", ProviderError("STREAM_INTERRUPTED")])
def test_permission_revocation_tells_client_to_erase_earlier_deltas(lab, operation, code, last):
    add_pdf(lab)

    def revoke():
        with lab.store.transaction(write=True) as db:
            db.execute(operation)

    lab.model.response = ["合成片段", revoke, last]
    events = ask(lab)
    assert [name for name, _ in events] == ["start", "delta", "error"]
    assert events[-1][1]["code"] == code
    assert "后续片段" not in str(events) and "合成片段" not in events[-1][1]["message"]
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM tutor_answers").fetchone()[0] == 0


def test_non_citation_brackets_survive_packets_history_and_context(lab):
    sentence = "令 $f[n]=x[0]+x[1]$，试算 A[1][0]。再看 `[1]` 与 [1](notes)。"
    lab.model.response = list(sentence)
    for document in (False, True):
        if document:
            add_pdf(lab)
        stream = ask(lab)
        assert stream[0][1]["retrieval"] == ("HIT" if document else "EMPTY")
        assert "".join(data["text"] for kind, data in stream if kind == "delta") == sentence
        assert [data for kind, data in stream if kind == "citation"] == []
        assert "未引用资料" in stream[-1][1]["notice"]
        assert history(lab)[-1]["text"] == sentence
    lab.model.response = list(sentence + "出处【1】[99]。")
    stream = ask(lab)
    assert history(lab)[-1]["text"] == sentence + "出处[1]。"
    assert [data["number"] for kind, data in stream if kind == "citation"] == [1]
    assert json.loads(lab.model.calls[-1][-1]["content"])["当前学习阶段"] == "尚未判分"
    ask(lab)
    assert lab.model.calls[-1][-2]["content"] == sentence + "出处。"
