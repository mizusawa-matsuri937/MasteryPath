"""P3 计时与口径的离线回归。真实 HTTP 单独跑命令，CI 不生成整库。"""

from itertools import pairwise

import httpx
import pytest

from contracts.materials import Original
from learning.library.extraction import extract
from tools.performance.search import measure
from tools.performance.search.__main__ import scale
from tools.performance.search.corpus import CASES, FULL_SIZE, samples, source
from tools.performance.search.measure import Document, original, search, summary


def test_scale_is_explicit_and_fixed():
    assert scale([]) == len({query for _, query, _ in CASES}) == 30
    assert scale(["--full"]) == FULL_SIZE == 10_000
    assert samples(30) == list(range(1, 31))
    picked = samples(FULL_SIZE)
    assert len(set(picked)) == 30 and (picked[0], picked[-1]) == (1, FULL_SIZE)
    for args in (
        ["--f"],
        ["--documents", "29"],
        ["--documents", "10000"],
        ["--full", "--documents", "30"],
    ):
        with pytest.raises(SystemExit):
            scale(args)


@pytest.mark.parametrize("number", [1, 30, 10_000])
def test_50_real_chunks_and_locations(number):
    body = source(number)
    assert len(body.decode().split("\n\n")) == 50
    chunks = extract(Original("l", "d", "v", "p3.txt", "text/plain", body), None)
    assert len(chunks) == 50
    assert [chunk.paragraph for chunk in chunks] == list(range(1, 51))
    assert [chunk.end_paragraph for chunk in chunks] == [*range(2, 51), 50]
    assert all(a.text[-80:] == b.text[:80] for a, b in pairwise(chunks))
    assert all(CASES[(number - 1) % 30][0] in c.text for c in chunks)


@pytest.mark.parametrize("bad", [True, False])
def test_first_body_byte_stops_timer_but_full_body_is_checked(monkeypatch, bad):
    now = [0]
    monkeypatch.setattr(measure, "perf_counter_ns", lambda: now[0])
    body = source(1)

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            now[0] += 3_000_000
            yield body[:1]
            now[0] += 60_000_000
            yield b"unexpected" if bad else body[1:]

    def send(request):
        now[0] += 2_000_000
        assert request.url.path == "/versions/v/original"
        return httpx.Response(200, stream=Stream())

    with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(send)) as client:
        row = original(client, Document(1, "d", "v"))
    assert row["ms"] == 5 and now[0] == 65_000_000
    assert ("error" in row) is bad


def test_search_validates_all_four_locations_and_degradation():
    content = source(1).decode()
    hits = [
        {
            "chunkId": f"chunk-{i}",
            "versionId": "v",
            "documentId": "d",
            "libraryId": "l",
            "versionNumber": 1,
            "historical": False,
            "paragraph": i + 1,
            "endParagraph": i + 2,
            "text": content[i * 720 : i * 720 + 800],
        }
        for i in range(4)
    ]
    result = {"method": "VECTOR", "hits": hits}

    def send(request):
        return httpx.Response(200, json=result)

    with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(send)) as client:

        def request():
            return search(client, "/search", "l", {"v": Document(1, "d", "v")}, 0)

        assert len(request()["hits"]) == 4
        result["method"] = "KEYWORD"
        assert summary([request()], 2000)["normal"] == 0
        for key, change in (
            ("historical", True),
            ("text", "错位"),
            ("libraryId", "other"),
            ("versionId", "old"),
            ("endParagraph", 9),
            ("chunkId", hits[0]["chunkId"]),
        ):
            result["hits"] = hits[:3] + [hits[3] | {key: change}]
            assert "error" in request()
        result["hits"] = hits[:3]
        assert "error" in request()


def test_all_samples_in_nearest_rank_and_failure_counts():
    rows = [{"ms": i} for i in range(1, 21)]
    rows[-1]["transportTimeout"] = True
    rows[-1]["error"] = "ReadTimeout"
    rows[4]["method"] = "KEYWORD"
    assert summary(rows, 18) == {
        "n": 20,
        "limitMs": 18,
        "maxMs": 20,
        "p95Ms": 19,
        "failed": 1,
        "overLimit": 2,
        "timeouts": 2,
        "degraded": 1,
        "normal": 17,
    }


def test_warmups_are_separate_and_failure_does_not_shrink_denominator(monkeypatch):
    calls = []

    def fetch(client, document):
        calls.append(("GET", document.number))
        return {"ms": 1}

    def query(client, url, library, versions, case):
        calls.append(("POST", case + 1))
        if case == 5:
            return {"ms": 3, "error": "INVALID_RESPONSE"}
        return {"ms": 2, "method": "VECTOR"}

    monkeypatch.setattr(measure, "original", fetch)
    monkeypatch.setattr(measure, "search", query)
    docs = [Document(n, f"d{n}", f"v{n}") for n in range(1, 31)]
    result = measure.measure(None, "/search", "l", docs)
    assert calls == [(verb, n) for verb in ("GET", "POST") for n in [*range(1, 6), *range(1, 31)]]
    assert result["search"]["warmupSummary"]["normal"] == 5
    assert result["search"]["summary"]["n"] == 30
    assert result["search"]["summary"]["normal"] == 29
    assert result["search"]["summary"]["failed"] == 1
