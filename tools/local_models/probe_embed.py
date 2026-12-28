"""Loopback embedding checks on synthetic texts, independent of the application."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import math
import time
import urllib.request

BASE = "http://127.0.0.1:18089/v1"
MODEL = "bge-small-zh-v1.5"


def embed(texts):
    data = json.dumps(
        {"model": MODEL, "input": texts, "encoding_format": "float"}, ensure_ascii=False
    ).encode()
    req = urllib.request.Request(
        BASE + "/embeddings", data=data, headers={"Content-Type": "application/json"}
    )
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.monotonic()
    with http.open(req, timeout=10) as res:
        items = json.load(res)["data"]
    elapsed = time.monotonic() - start
    assert [i["index"] for i in items] == list(range(len(texts) if isinstance(texts, list) else 1))
    vectors = [i["embedding"] for i in items]
    for v in vectors:
        assert len(v) == 512 and abs(math.hypot(*v) - 1.0) < 1e-4
    return vectors, elapsed


def dot(v, w):
    return sum(x * y for x, y in zip(v, w))


def main():
    question = "进程调度器的作用是什么？"
    texts = [
        "进程调度器从就绪进程中选择一个进程占用处理器。",
        "地球表面的大部分区域都被海洋覆盖。",
        "桃树开花后可以结出桃子。",
    ]
    (q,), single = embed(question)
    vs, batch = embed(texts)
    similarity = [dot(q, v) for v in vs]
    assert similarity[0] > max(similarity[1:]), similarity
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(embed, [[question], [question], ["处理器调度" * 80] * 2]))
    assert dot(q, responses[0][0][0]) > 0.9999
    record = {
        "model": MODEL,
        "dim": len(q),
        "times_s": {"single": single, "batch": batch, "parallel": [e for _, e in responses]},
        "question": question,
        "passages": texts,
        "similarity": similarity,
    }
    (Path(__file__).parent / ".local" / "probe-embed-results.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("PASS", record)


if __name__ == "__main__":
    main()
