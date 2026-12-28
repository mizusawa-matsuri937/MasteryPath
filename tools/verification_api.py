"""Loopback-only entry for synthetic acceptance runs with a pre-authorized API counter."""

import argparse
import os
from pathlib import Path

import uvicorn

from tools.deepseek import configure_probe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    opts = parser.parse_args()
    path = os.environ.get("MP_DB")
    if not path or Path(path).exists():
        parser.error("验收服务只能使用新的临时数据库。")
    configure_probe()
    uvicorn.run(
        "server.main:app", host="127.0.0.1", port=opts.port, access_log=False, log_level="warning"
    )


if __name__ == "__main__":
    main()
