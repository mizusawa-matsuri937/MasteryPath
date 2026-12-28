"""按客户端可用时刻计时。所有失败、降级和预热均留下样本，正文校验在计时后完成。"""

from dataclasses import dataclass
from math import ceil
from time import perf_counter_ns

import httpx

from .corpus import CASES, PARAGRAPHS, STRIDE, samples, source

WARMUPS = 5


@dataclass(frozen=True)
class Document:
    number: int
    document: str
    version: str


def _ms(start: int) -> float:
    return (perf_counter_ns() - start) / 1_000_000


def _failure(start: int, error: Exception) -> dict:
    return {
        "ms": _ms(start),
        "error": type(error).__name__,
        "transportTimeout": isinstance(error, httpx.TimeoutException),
    }


def original(client: httpx.Client, item: Document) -> dict:
    url = f"versions/{item.version}/original"
    row = {"volume": item.number}
    start = perf_counter_ns()
    try:
        with client.stream("GET", url) as response:
            # 读到第一字节正文才停表。之后继续读完，空响应、错误页和截断都不能通过。
            stream = response.iter_raw()
            first = next((block for block in stream if block), b"")
            row.update(ms=_ms(start), http=response.status_code)
            if (
                response.status_code != 200
                or not first
                or first + b"".join(stream) != source(item.number)
            ):
                row["error"] = "INVALID_ORIGINAL"
    except httpx.HTTPError as exc:
        failure = _failure(start, exc)
        if "ms" in row:
            failure["ms"] = row["ms"]
        row.update(failure)
    return row


def _locations(hits: list, versions: dict[str, Document], library: str, topic: str) -> list[dict]:
    if len(hits) != 4 or len({hit["chunkId"] for hit in hits}) != 4:
        raise ValueError("HIT_COUNT")
    locations = []
    for hit in hits:
        item = versions[hit["versionId"]]
        paragraph = hit["paragraph"]
        if type(paragraph) is not int or not 1 <= paragraph <= PARAGRAPHS:
            raise ValueError("BAD_PARAGRAPH")
        start = (paragraph - 1) * STRIDE
        expected = source(item.number).decode()[start : start + 800]
        if (
            not hit["chunkId"]
            or hit["libraryId"] != library
            or hit["documentId"] != item.document
            or hit["versionNumber"] != 1
            or hit["historical"] is not False
            or hit["endParagraph"] != min(paragraph + 1, PARAGRAPHS)
            or hit["text"] != expected
            or topic != CASES[(item.number - 1) % len(CASES)][0]
        ):
            raise ValueError("INVALID_SOURCE")
        locations.append({"volume": item.number, "paragraph": paragraph})
    if len({(loc["volume"], loc["paragraph"]) for loc in locations}) != 4:
        raise ValueError("DUPLICATE_SOURCE")
    return locations


def search(
    client: httpx.Client, url: str, library: str, versions: dict[str, Document], case: int
) -> dict:
    topic, query, _ = CASES[case]
    row = {"case": case + 1, "question": query, "topic": topic}
    start = perf_counter_ns()
    try:
        response = client.post(url, json={"query": query})
        payload = response.json()
        row.update(ms=_ms(start), http=response.status_code)
        if response.status_code != 200 or payload["method"] not in ("VECTOR", "KEYWORD"):
            row["error"] = "INVALID_RESPONSE"
        else:
            row["method"] = payload["method"]
            row["hits"] = _locations(payload["hits"], versions, library, topic)
    except httpx.HTTPError as exc:
        row.update(_failure(start, exc))
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        row.setdefault("ms", _ms(start))
        row["error"] = str(exc) if type(exc) is ValueError else type(exc).__name__
    return row


def summary(rows: list[dict], limit_ms: int) -> dict:
    times = sorted(row["ms"] for row in rows)
    return {
        "n": len(rows),
        "limitMs": limit_ms,
        "maxMs": times[-1],
        "p95Ms": times[ceil(0.95 * len(times)) - 1],
        "failed": sum("error" in r for r in rows),
        "overLimit": sum(t > limit_ms for t in times),
        "timeouts": sum(bool(r.get("transportTimeout")) or r["ms"] > limit_ms for r in rows),
        "degraded": sum(r.get("method") == "KEYWORD" for r in rows),
        "normal": sum(
            "error" not in r and r["ms"] <= limit_ms and r.get("method") != "KEYWORD" for r in rows
        ),
    }


def measure(client: httpx.Client, url: str, library: str, documents: list[Document]) -> dict:
    versions = {d.version: d for d in documents}
    picked = samples(len(documents))
    result = {}
    for name, limit, operation in (
        ("original", 1500, lambda i: original(client, documents[picked[i] - 1])),
        ("search", 2000, lambda i: search(client, url, library, versions, i)),
    ):
        warm = [operation(i) for i in range(WARMUPS)]
        timed = [operation(i) for i in range(len(CASES))]
        result[name] = {
            "warmups": warm,
            "warmupSummary": summary(warm, limit),
            "samples": timed,
            "summary": summary(timed, limit),
        }
    return result
