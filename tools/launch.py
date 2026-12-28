"""Start a loopback development instance. Never attach to, replace, or stop unrelated services."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = ROOT / ".local/credentials/deepseek.key"
PYTHON = ROOT / ".venv/bin/python"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def loopback(port):
    return f"http://127.0.0.1:{port}"


def available(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def check(url):
    try:
        with HTTP.open(url, timeout=1.5) as r:
            data = json.load(r)
        return data.get("status") == "ok"
    except (urllib.error.URLError, OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def wait_until(child, predicate, stop, deadline):
    while not stop.is_set():
        if child.poll() is not None:
            raise RuntimeError(f"服务提前退出，状态码 {child.returncode}。请检查启动输出。")
        if predicate():
            return
        if time.monotonic() > deadline:
            raise RuntimeError("服务启动超时，请检查端口、依赖和可用内存。")
        stop.wait(0.25)
    raise KeyboardInterrupt


@contextmanager
def process(command, **options):
    child = subprocess.Popen(command, cwd=ROOT, start_new_session=True, **options)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


def select_llm(mode: str) -> str:
    """Select the API only if configured, without loading the credential into the launcher."""
    if mode not in ("auto", "deepseek", "off"):
        raise RuntimeError("此启动器只支持 DeepSeek API 或离线模式，不下载或启动模型权重。")
    if mode == "off":
        return "off"
    if not KEY.is_file():
        if mode == "deepseek":
            raise RuntimeError("请先在自己的终端运行 python3 tools/serve.py configure-deepseek。")
        return "off"
    return "deepseek"


def build():
    if not (shutil.which("uv") and shutil.which("npm")):
        raise RuntimeError("请先安装 uv 与 Node.js 24（含 npm），再重新启动。")
    subprocess.run(["uv", "sync", "--frozen"], cwd=ROOT, check=True)
    lock = ROOT / "web/package-lock.json"
    marker = ROOT / "web/node_modules/.masterypath-lock"
    if not marker.is_file() or marker.read_bytes() != lock.read_bytes():
        subprocess.run(["npm", "--prefix", "web", "ci", "--no-audit", "--no-fund"], cwd=ROOT, check=True)
        marker.write_bytes(lock.read_bytes())
    subprocess.run(["npm", "--prefix", "web", "run", "build"], cwd=ROOT, check=True)


def create_demo(env: dict) -> Path:
    print("正在创建本次演示专用的两间课堂、账号、作业和个人记录…", flush=True)
    args = [str(PYTHON), "-m", "tools.rehearsal"]
    result = subprocess.run(
        args, check=True, env=env, cwd=ROOT, stdout=subprocess.PIPE, text=True, timeout=180
    )
    demo = Path(result.stdout.strip().splitlines()[-1]).resolve(strict=True)
    parent = (ROOT / ".local/demos").resolve(strict=True)
    if demo.parent.parent != parent or demo.name != "rehearsal.sqlite3":
        raise RuntimeError("演练实例初始化失败，请检查新目录是否就绪。")
    print("演练使用独立数据库。请私下查看本次登录信息，投屏前关闭该文件。", flush=True)
    print(demo.parent / "本次演示账号.txt", flush=True)
    return demo


def child_environment() -> dict[str, str]:
    env = {
        name: os.environ[name]
        for name in ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "MP_DB", "MP_OCR_LANG")
        if name in os.environ
    }
    if "MP_EVAL_LEDGER" in os.environ:
        path = os.environ["MP_EVAL_LEDGER"]
        if not path.strip():
            raise RuntimeError("显式指定的验证计数库路径不能为空。")
        env["MP_EVAL_LEDGER"] = str(Path(path).absolute())
    return env


def main():
    parser = argparse.ArgumentParser(
        description="在本机启动学习空间，使用已配置的 DeepSeek API 或离线学习。"
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--llm", choices=("auto", "deepseek", "off"), default="auto")
    parser.add_argument("--demo", action="store_true", help="生成新的隔离教学班，不写入日常空间")
    parser.add_argument("--open", action="store_true", help="就绪后打开默认浏览器")
    parser.add_argument("--no-build", action="store_true", help="复用已构建的 Web 和 Python 环境")
    opt = parser.parse_args()
    if not 1 <= opt.port <= 65535 or not available(opt.port):
        parser.error("端口无效或已占用。请用 --port 指定另一个可用端口。")
    if not opt.no_build:
        build()
    if not PYTHON.is_file() or not (ROOT / "web/dist/index.html").is_file():
        parser.error("缺少依赖或 Web 构建，请去掉 --no-build 后重试。")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())
    # Classroom demonstrations are safe to repeat without spending a configured API balance.
    mode = select_llm("off" if opt.demo and opt.llm == "auto" else opt.llm)
    if mode == "off":
        print("离线模式。可使用资料检索、个人记录、教师题、手动自测和复习。", flush=True)
    else:
        print("已选 DeepSeek API。仅使用获准资料，向导师提问和生成内容可能产生费用。", flush=True)
    cmd = [str(PYTHON), str(ROOT / "tools/serve.py"), "--port", str(opt.port), "--llm", mode]
    # This shortcut is for local use. Production configuration is loaded by the deployment entry.
    env = child_environment()
    if opt.demo:
        env.pop("MP_DB", None)
        env["MP_DB"] = str(create_demo(env))
    with process(cmd, env=env) as server:
        url = loopback(opt.port)
        wait_until(server, lambda: check(url + "/api/v1/health"), stop, time.monotonic() + 60)
        print(f"MasteryPath 已就绪  {url}   按 Ctrl+C 结束本次启动的服务。", flush=True)
        if opt.open:
            webbrowser.open(url)
        while not stop.wait(1):
            if server.poll() is not None:
                raise RuntimeError("学习服务已退出。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from None
