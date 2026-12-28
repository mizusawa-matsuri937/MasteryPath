"""Run Playwright in Chrome on synthetic data, never on the developer's own service."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from make_handouts import main as make_handouts
from smoke_space import ROOT, free_address, service


def run(script: str, **settings: str) -> None:
    # Override any existing testing server, clock, image output, or developer application config.
    env = {k: v for k, v in os.environ.items() if not k.startswith("MP_") or k == "MP_CHROME_PATH"}
    env.update(settings)
    subprocess.run(["npm", "--prefix", "web", "run", script], cwd=ROOT, env=env, check=True)


def exercise(folder: Path, mode: str, screenshots: dict[str, str]) -> None:
    with free_address() as address:
        port = httpx.URL(address).port
    if mode == "fixtures":
        run("test:e2e", MP_E2E_PORT=str(port), **screenshots)
        return
    args = dict(screenshots, MP_E2E_URL=address)
    clock = None
    if mode in ("clock", "teaching"):
        clock = folder / "time.txt"
        clock.write_text("2026-12-30T18:59:00+08:00\n", encoding="utf-8")
        args["MP_E2E_CLOCK_FILE"] = str(clock)
    use_models = mode == "models"
    embedding = "http://127.0.0.1:18089/v1" if use_models else None
    database = folder / f"{mode}.sqlite3"
    if mode == "teaching":
        args["MP_E2E_DATABASE"] = str(database)
        args["MP_E2E_SERVER"] = str(ROOT)
    with (
        httpx.Client(base_url=address + "/api/v1/", trust_env=False, timeout=10) as client,
        service(client, database, embedding, local_chat=use_models, clock=clock),
    ):
        run(f"test:e2e:{mode}", **args)


def check_rehearsal(directory: Path, screenshots: dict[str, str]):
    """Use separate synthetic roles from a new dataset. Never read credentials from disk."""
    sys.path.insert(0, str(ROOT))
    from tools.rehearsal import BEIJING, generate

    for name in tuple(os.environ):
        if name.startswith("MP_") and name != "MP_CHROME_PATH":
            os.environ.pop(name)
    os.environ["MP_REMOTE_ENABLED"] = "0"
    database, accounts = generate(directory / "example", datetime.now(BEIJING))
    with free_address() as address:
        url = address + "/api/v1/"
    with (
        httpx.Client(base_url=url, trust_env=False, timeout=10) as client,
        service(client, database, None),
    ):
        env = {**os.environ, **screenshots, "MP_E2E_URL": address}
        subprocess.run(
            ["node", "tools/check_rehearsal.mjs"],
            check=True,
            cwd=ROOT,
            env=env,
            input=json.dumps({key: value.login() for key, value in accounts.items()}),
            text=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearsal", action="store_true", help="另开合成演练库，检查四个角色的入口")
    parser.add_argument("--models", action="store_true", help="追加真实本机 Qwen 与 BGE 的浏览器流程")
    parser.add_argument("--screenshots", action="store_true", help="把合成场景截图写到新的本地目录")
    opt = parser.parse_args()
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("请先运行 make setup 和 make build。")
    local = ROOT / ".local"
    local.mkdir(mode=0o700, exist_ok=True)
    make_handouts()
    screenshots = {}
    with TemporaryDirectory(dir=local, prefix="browser-") as directory:
        if opt.screenshots:
            output = local / ("screens-" + Path(directory).name)
            output.mkdir(mode=0o700)
            print(f"截图目录 {output}", flush=True)
            screenshots["MP_E2E_SCREENSHOTS"] = str(output)
        modes = ["fixtures", "live", "clock", "teaching"]
        if opt.models:
            modes.append("models")
        for mode in modes:
            exercise(Path(directory), mode, screenshots)
        if opt.rehearsal:
            check_rehearsal(Path(directory), screenshots)


if __name__ == "__main__":
    main()
