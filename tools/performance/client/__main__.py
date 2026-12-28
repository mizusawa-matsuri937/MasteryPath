"""一次只运行一个场景。仅监听临时回环端口，不接收现有数据库或外部地址。"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .scenarios import PLANS, prepare, verify_database

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DIST = ROOT / "web/dist"


@contextmanager
def local_server(db):
    import uvicorn
    from starlette.responses import Response
    from starlette.routing import Route

    from server.main import create_app

    app = create_app(db)

    async def probe(request):
        # 独立于应用接口，仅在本次回环实例上测量双向有效吞吐量。
        if request.method == "GET":
            return Response(bytes(1_000_000))
        return Response(status_code=204 if len(await request.body()) == 1_000_000 else 400)

    # 保留生产应用的 lifespan 和 request.app。测试探针不进入交付应用。
    route = Route("/__probe", probe, methods=["GET", "POST"])
    app.router.routes.insert(0, route)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("临时服务启动失败。")
                time.sleep(0.025)
            yield f"http://127.0.0.1:{port}/"
        finally:
            server.should_exit = True
            worker.join(15)
            if worker.is_alive():
                raise RuntimeError("临时服务未按期退出。")


def environment(db):
    commit = (
        subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
        ).stdout.strip()
        if (ROOT / ".git").exists()
        else ""
    )
    digest = hashlib.sha256()
    for path in sorted(DIST.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(DIST).as_posix().encode())
            digest.update(path.read_bytes())
    space = shutil.disk_usage(db.parent)
    return {
        "startedAt": datetime.now(UTC).isoformat(),
        "commit": commit or None,
        "distSha256": digest.hexdigest(),
        "bankSha256": hashlib.sha256(
            (ROOT / "fixtures/m3/question-bank-template.xlsx").read_bytes()
        ).hexdigest(),
        "os": platform.system() + " " + platform.release(),
        "arch": platform.machine(),
        "cpuLogical": os.cpu_count(),
        "memoryBytes": os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"),
        "storageBytes": space.total,
        "freeBytes": space.free,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "llm": "off",
        "service": "single-process loopback HTTP, temporary SQLite, synthetic data",
    }


def run(scenario, db):
    plan = PLANS[scenario]
    info = environment(db)
    data = prepare(db, plan)
    with local_server(db) as url:
        config = {"plan": plan, "base": url, "data": data}
        result = subprocess.run(
            ["node", str(HERE / "browser.mjs")],
            cwd=ROOT,
            input=json.dumps(config),
            text=True,
            stdout=subprocess.PIPE,
            timeout=1800,
            check=True,
        )
    metrics = json.loads(result.stdout)
    if plan["online"]:
        with closing(sqlite3.connect(db)) as conn:
            metrics["database"] = verify_database(conn, plan, data["jobs"])
            metrics["ok"] &= metrics["database"]["ok"]
    return {
        "scenario": scenario,
        "diagnosticOnly": scenario == "smoke",
        "environment": info,
        "plan": plan,
        **metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, choices=PLANS)
    parser.add_argument("--out", required=True, type=Path, help="新建脱敏 JSON 报告，已有文件不覆盖")
    args = parser.parse_args()
    if args.out.exists() or args.out.suffix != ".json":
        parser.error("请指定未使用的 .json 路径。")
    if not (DIST / "index.html").is_file():
        parser.error("请先构建候选 web/dist。")
    keep = ("HOME", "TMPDIR", "LANG", "LC_ALL", "PATH", "MP_CHROME_PATH")
    clean = {key: os.environ[key] for key in keep if key in os.environ}
    os.environ.clear()
    os.environ.update(clean, MP_REMOTE_ENABLED="0", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mp-client-") as tmp:
        db = Path(tmp) / "synthetic.sqlite3"
        report = run(args.scenario, db)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    for item in report["series"]:
        print(item["name"], json.dumps(item["summary"], ensure_ascii=False))
    if not report["ok"]:
        raise SystemExit("性能或验证条件未满足，见本次报告。")


if __name__ == "__main__":
    main()
