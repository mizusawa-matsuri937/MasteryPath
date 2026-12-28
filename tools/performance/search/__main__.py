"""运行 python -m tools.performance.search。仅在一次性环境中测试回环 HTTP。"""

import argparse
import json
import os
import platform
import resource
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .corpus import CASES, FULL_SIZE, question_digest


def scale(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--documents", type=int, help="小样本卷数，30 至 200")
    group.add_argument("--full", action="store_true", help="明确选择全规模 10,000 份，每份 50 段")
    opts = parser.parse_args(args)
    if opts.documents is not None and not len(CASES) <= opts.documents <= 200:
        parser.error("小样本限 30 至 200 份。全量须显式使用 --full。")
    return FULL_SIZE if opts.full else (opts.documents or len(CASES))


def main(count: int) -> int:
    import httpx
    import uvicorn

    from learning.providers.embedding import LocalEncoder

    from .drive import CheckFailed, execute
    from .measure import WARMUPS

    report = {
        "scenario": "P3",
        "requested": count,
        "fullScale": count == FULL_SIZE,
        "startedAt": datetime.now(UTC).isoformat(),
        "environment": {
            "platform": platform.system(),
            "architecture": platform.machine(),
            "cpuCount": os.cpu_count(),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "httpx": httpx.__version__,
            "uvicorn": uvicorn.__version__,
            "transport": "HTTP loopback",
            "concurrency": 1,
            "encoder": LocalEncoder.name,
            "llm": "off",
            "questionSha256": question_digest(),
        },
    }
    with TemporaryDirectory(prefix="mp-p3-") as temp:
        directory = Path(temp)
        free = shutil.disk_usage(directory).free
        try:
            execute(directory, count, report)
        except CheckFailed as exc:
            report["error"] = str(exc)
        except (OSError, httpx.HTTPError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            report["error"] = type(exc).__name__
        allocated = sum(f.stat().st_blocks * 512 for f in directory.iterdir() if f.is_file())
    report["resources"] = {
        "freeBeforeBytes": free,
        "workAllocatedBytes": allocated,
        "freeAfterBytes": shutil.disk_usage(directory.parent).free,
        "temporaryRemoved": not directory.exists(),
        "peakRssBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
    }
    report["passedLocalChecks"] = "error" not in report and all(
        report[metric]["summary"]["normal"] == len(CASES)
        and report[metric]["warmupSummary"]["failed"] == 0
        and report[metric]["warmupSummary"]["n"] == WARMUPS
        for metric in ("original", "search")
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passedLocalChecks"] else 1


if __name__ == "__main__":
    count = scale(sys.argv[1:])
    # 清空当前独立命令继承的服务配置后再加载应用；不接入开发数据库、凭据或代理。
    for key in tuple(os.environ):
        if key not in {"PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT"}:
            del os.environ[key]
    os.environ.update(
        MP_REMOTE_ENABLED="0", OPENBLAS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1", OMP_NUM_THREADS="1"
    )
    sys.exit(main(count))
