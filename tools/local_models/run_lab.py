"""Run both offline services in the foreground. Stops only its own child processes."""

import argparse
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
MODELS = {"chat": (18088, "qwen3-4b-instruct-2507"), "embed": (18089, "bge-small-zh-v1.5")}
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def require_free(ports):
    for port in ports:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
            except OSError as ex:
                raise SystemExit("Port %s is already in use. No service started." % port) from ex


def ready(port, alias):
    url = f"http://127.0.0.1:{port}/v1/models"
    try:
        with http.open(f"http://127.0.0.1:{port}/health", timeout=1) as res:
            if json.load(res).get("status") != "ok":
                return False
        with http.open(url, timeout=1) as res:
            return any(entry["id"] == alias for entry in json.load(res)["data"])
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return False


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--cpu", action="store_true", help="Disable Metal GPU for chat")
    args.add_argument(
        "--probe", action="store_true", help="Run synthetic probes and exit after both succeed"
    )
    opt = args.parse_args()
    require_free(port for port, _ in MODELS.values())
    shutdown = threading.Event()
    for sig in [signal.SIGINT, signal.SIGTERM, signal.SIGHUP]:
        signal.signal(sig, lambda *_: shutdown.set())
    children = {}
    try:
        for name in MODELS:
            command = "chat-cpu" if opt.cpu and name == "chat" else name
            children[name] = subprocess.Popen([str(ROOT / "service.sh"), command], cwd=ROOT)
        deadline = time.monotonic() + 90
        while not shutdown.wait(0.25):
            for name, proc in children.items():
                if proc.poll() is not None:
                    raise SystemExit(f"{name} exited with status {proc.returncode}")
            if all(ready(*pair) for pair in MODELS.values()):
                break
            if time.monotonic() > deadline:
                raise SystemExit("Model startup took more than 90 seconds")
        if shutdown.is_set():
            return
        print(
            "Ready",
            *(f"{name} http://127.0.0.1:{port}/v1" for port, name in MODELS.values()),
            sep="\n",
            flush=True,
        )
        if opt.probe:
            for filename in ("probe_embed.py", "probe.py"):
                subprocess.run([sys.executable, str(ROOT / filename)], cwd=ROOT, check=True)
            return
        while not shutdown.wait(1):
            for name, proc in children.items():
                if proc.poll() is not None:
                    raise SystemExit(f"{name} exited with status {proc.returncode}")
    finally:
        # Ctrl+C reaches the foreground process group, including both children.
        # Let them finish their first shutdown before sending another signal.
        if shutdown.is_set():
            for proc in children.values():
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
        for proc in children.values():
            if proc.poll() is None:
                proc.terminate()
        for proc in children.values():
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        print("Stopped local inference processes", flush=True)


if __name__ == "__main__":
    main()
