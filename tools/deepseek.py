"""Opt-in verification using a single, non-overwritable request counter."""

from __future__ import annotations

import argparse
import os
from collections.abc import MutableMapping
from pathlib import Path

from learning.providers import quota
from tools.serve import KEY, ROOT, configure


def ledger() -> Path:
    return Path(os.environ.get("MP_EVAL_LEDGER") or ROOT / ".local/evaluation.sqlite3").absolute()


def configure_probe(target: MutableMapping[str, str] | None = None) -> None:
    path = ledger()
    env = target if target is not None else os.environ
    try:
        used, limit = quota.status(path)
        if used >= limit:
            raise quota.QuotaError("本次验证已达到请求上限。")
        # Never route a test credential to an endpoint inherited from another project.
        for name in tuple(env):
            if name.startswith(("MP_LLM_", "MP_EMBED_", "MP_OCR_")):
                env.pop(name)
        source = Path(os.environ.get("MP_DEEPSEEK_KEY_FILE") or KEY)
        configure(env, "deepseek", source)
        env["MP_EVAL_LEDGER"] = str(path)
    except (ValueError, quota.QuotaError, OSError) as exc:
        raise SystemExit(f"无法启动 API 复验。{exc}") from None


def main():
    parser = argparse.ArgumentParser(description="为已获授权的合成样本建立跨进程请求计数。")
    sub = parser.add_subparsers(dest="action", required=True)
    command = sub.add_parser("init", help="仅创建一次，不覆盖已有计数")
    command.add_argument("--limit", type=int, required=True, help="已获准的最大请求次数")
    sub.add_parser("status", help="检查已预留次数，不读取 API 密钥或发起网络请求")
    args = parser.parse_args()
    path = ledger()
    if args.action == "init":
        try:
            quota.create(path, args.limit)
        except FileExistsError:
            parser.error("该位置已有计数库，不可重置。可用 status 查看。")
    used, limit = quota.status(path)
    print(f"API 验证已预留 {used} 次，上限 {limit} 次。计入失败、重试和型号查询。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, quota.QuotaError) as exc:
        raise SystemExit(str(exc)) from None
