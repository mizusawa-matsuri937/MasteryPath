"""Small loopback functional probe using invented course content, not a performance run."""

import json
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:18088/v1"
MODEL = "qwen3-4b-instruct-2507"
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request(name, system, user, *, stream=False, as_json=False, max_tokens=150):
    data = {
        "model": MODEL,
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "seed": 7118,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": stream,
    }
    if as_json:
        data["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(data, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    text, first, finish, done = "", None, None, False
    with http.open(req, timeout=80) as res:
        if stream:
            assert res.headers.get_content_type() == "text/event-stream"
            for line in res:
                if not line.startswith(b"data:"):
                    continue
                raw = line[5:].strip()
                if raw == b"[DONE]":
                    done = True
                    break
                packet = json.loads(raw)
                if not packet.get("choices"):
                    continue
                choice = packet["choices"][0]
                chunk = choice["delta"].get("content") or ""
                if first is None and chunk.strip():
                    first = time.monotonic() - started
                text += chunk
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
            assert done, "missing [DONE]"
        else:
            payload = json.load(res)
            choice = payload["choices"][0]
            text = choice["message"]["content"]
            finish = choice["finish_reason"]
    elapsed = time.monotonic() - started
    result = {
        "name": name,
        "first_s": first,
        "total_s": elapsed,
        "finish": finish,
        "text": text,
        "request": data,
    }
    print(name, f"first={first} total={elapsed:.3f} finish={finish}", text, flush=True)
    assert text.strip() and finish == "stop"
    return result


def main():
    with http.open(BASE + "/models", timeout=4) as res:
        models = json.load(res)
        assert MODEL in {m["id"] for m in models["data"]}
    records = []
    records.append(
        request(
            "plain",
            "你是中文学习导师。只给一句话，50 字以内。",
            "先进先出队列中，先加入 A 再加入 B，第一次出队的是哪一个？请说明理由。",
        )
    )
    assert "A" in records[-1]["text"]
    records.append(
        request(
            "sse",
            "你是资料核对助手。用一个简短中文句子回答，只表达材料明确提供的内容。句末必须原样复制所用片段的方括号编号，按 [编号] 引用，不得丢掉英文方括号。不要引用没有用到的材料。",
            "材料 [1] 进程调度器负责从就绪队列中选择一个进程使用处理器。\n材料 [2] 编译器可以将源语言转换为目标语言。\n问题：进程调度器的作用是什么？",
            stream=True,
        )
    )
    assert "[1]" in records[-1]["text"] and "就绪" in records[-1]["text"]
    assert "[2]" not in records[-1]["text"]
    records.append(
        request(
            "map",
            "只输出 JSON 对象。不要使用 Markdown。不要附加解释。",
            '制作“操作系统入门”知识地图草稿。输出 {"modules":[{"title":"模块名称","points":[{"name":"知识点名称","type":"概念"}]}]}。'
            "需要 3 个有不同标题的模块，每模块 2 个知识点，每个 type 只能是记忆、流程、概念、设计之一。标题和名字均用中文。",
            as_json=True,
            max_tokens=800,
        )
    )
    doc = json.loads(records[-1]["text"])
    modules = doc["modules"]
    assert 3 <= len(modules) <= 6
    assert len({m["title"] for m in modules}) == len(modules)
    for m in modules:
        assert m["title"].strip() and 2 <= len(m["points"]) <= 5
        for p in m["points"]:
            assert p["name"].strip() and p["type"] in {"记忆", "流程", "概念", "设计"}
    (Path(__file__).parent / ".local" / "probe-results.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("PASS", len(records), "requests, validated modules", len(modules))


if __name__ == "__main__":
    main()
