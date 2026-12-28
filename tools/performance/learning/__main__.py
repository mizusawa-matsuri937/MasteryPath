"""Measure learning actions in an isolated browser. No external generation by default."""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import uvicorn

from server.main import create_app
from tools.classroom import ROOT, classroom, get
from tools.rehearsal import personal

from .results import LIMITS, summarize
from .samples import QUESTIONS, make_images


@contextmanager
def serve(path: Path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(path), host="127.0.0.1", port=port, log_level="error", access_log=False
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("隔离服务未能启动。")
                time.sleep(0.04)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(7)
            if thread.is_alive():
                raise RuntimeError("验收服务未正常关闭。")


def measure(folder: Path, scenario: str, use_provider: bool, short: bool):
    simulated = scenario != "ocr" and not use_provider
    images = make_images(folder / "images") if scenario == "ocr" else []
    path = folder / "application.sqlite3"
    with classroom(path, size=1) as group:
        user = group.accounts["student1"]
        course = group.scope
        scope = personal(group.students[0])
        point = get(group.students[0], "/paths/" + scope)["modules"][0]["points"][0]["id"]
    provider = nullcontext()
    model = "Tesseract"
    if simulated:
        from tests.performance.learning.simulation import provider as stub

        provider = stub()
        model = "offline-test-double"
    elif use_provider:
        from tools.deepseek import configure_probe

        configure_probe()
        model = os.environ["MP_LLM_MODEL"]
    browser_env = {
        k: os.environ[k]
        for k in ("PATH", "TMPDIR", "HOME", "SYSTEMROOT", "LANG", "MP_CHROME_PATH")
        if k in os.environ
    }
    with provider, serve(path) as url:
        payload = {
            "scenario": scenario,
            "base": url,
            "login": user.login(),
            "scope": scope,
            "point": point,
            "course": course,
            "images": [str(folder / "images" / i["file"]) for i in images],
            "questions": QUESTIONS,
            "short": short,
            "simulated": simulated,
        }
        proc = subprocess.run(
            ["node", str(Path(__file__).with_name("browser.mjs"))],
            cwd=ROOT,
            check=False,
            env=browser_env,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=1700,
        )
    if proc.returncode:
        raise SystemExit(
            f"浏览器未能完成 {scenario}，退出码 {proc.returncode}。请确认已构建本版本、已安装 Chrome 且测试环境允许启动。"
        )
    data = json.loads(proc.stdout)
    summary = summarize(scenario, data["rows"], simulated=simulated)
    return {
        "scenario": scenario,
        "service": model,
        "client": data["client"],
        "system": platform.platform(),
        "network": "loopback HTTP, no external RTT or bandwidth certification",
        "clock": "performance.now, click through first painted result",
        "images": images,
        "summary": summary,
        "observations": data["rows"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--scenario", choices=tuple(LIMITS), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="仅执行一条计时工具自检，不能用于达标结论")
    parser.add_argument("--deepseek", action="store_true", help="仅在另行授权后使用共享计数进行计费测试")
    args = parser.parse_args()
    if args.deepseek and (args.scenario == "ocr" or args.smoke):
        parser.error("OCR 和计时工具自检禁止启用生成服务。")
    if args.out.exists() or args.out.is_symlink():
        parser.error("请指定新的结果文件。")
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("请先构建本版本 Web。")
    for name in tuple(os.environ):
        if name.startswith("MP_") and name not in (
            "MP_EVAL_LEDGER",
            "MP_DEEPSEEK_KEY_FILE",
            "MP_CHROME_PATH",
        ):
            del os.environ[name]
    os.environ["MP_REMOTE_ENABLED"] = "0"
    os.environ["OMP_THREAD_LIMIT"] = "1"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        data = measure(Path(folder), args.scenario, args.deepseek, args.smoke)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")
    s = data["summary"]
    print(args.scenario, data["service"], json.dumps(s, ensure_ascii=False))
    if s["ok"] != s["samples"] or s["warmupFailures"] or s["samples"] != (1 if args.smoke else 20):
        raise SystemExit(1)
    if s["phase"] == "application" and not args.smoke and not s["withinSampleLimits"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
