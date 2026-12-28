"""Development launcher. No outbound model requests unless a model is configured."""

from __future__ import annotations

import argparse
import getpass
import os
import stat
import sys
import tempfile
from collections.abc import MutableMapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = ROOT / ".local" / "credentials" / "deepseek.key"


def save_key(path: Path, value: str) -> None:
    if not value or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value):
        raise ValueError("请输入非空且不含空格的密钥。")
    if path.parent.is_symlink() or path.parent.parent.is_symlink() or path.is_symlink():
        raise ValueError("凭据目录不能是符号链接。")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="ascii") as tmp:
        tmp.write(value)
    os.replace(tmp.name, path)


def deepseek_key(path: Path) -> str:
    if (
        not path.is_file()
        or path.is_symlink()
        or path.parent.is_symlink()
        or path.parent.parent.is_symlink()
    ):
        raise ValueError("请先运行 python3 tools/serve.py configure-deepseek，或配置 MP_LLM_API_KEY。")
    if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("密钥文件不能向其他用户开放，请重新配置。")
    try:
        value = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise ValueError("本机密钥文件无法读取，请重新配置。") from None
    if not value or not value.isprintable() or any(c.isspace() for c in value):
        raise ValueError("本机密钥格式无效，请重新配置。")
    return value


def configure(env: MutableMapping[str, str], model: str, keyfile: Path = KEY) -> None:
    if model == "env":
        return
    if model not in ("deepseek", "off"):
        raise ValueError("只支持已授权的 API 或离线模式。")
    for name in tuple(env):
        if (
            name.startswith("MP_EMBED_")
            or (name.startswith("MP_OCR_") and name != "MP_OCR_LANG")
            or (model == "off" and name.startswith("MP_LLM_"))
        ):
            env.pop(name)
    if model == "off":
        env["MP_REMOTE_ENABLED"] = "0"
        return
    if model == "deepseek":
        if "MP_EVAL_LEDGER" in env:
            from learning.providers import quota

            try:
                used, limit = quota.status(Path(env["MP_EVAL_LEDGER"]))
                if used >= limit:
                    raise ValueError("已达到本次验证上限。")
            except quota.QuotaError as exc:
                raise ValueError(str(exc)) from None
        key = env.get("MP_LLM_API_KEY") or deepseek_key(keyfile)
        env.update(
            MP_REMOTE_ENABLED="1",
            MP_LLM_BASE_URL="https://api.deepseek.com",
            MP_LLM_MODEL="deepseek-flash",
            MP_LLM_API_KEY=key,
        )


def main():
    parser = argparse.ArgumentParser(description="在本机启动 MasteryPath 或私下配置开发用的模型服务。")
    parser.add_argument("action", choices=["start", "configure-deepseek"], nargs="?", default="start")
    parser.add_argument("--llm", choices=["off", "deepseek"], default="off")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.action == "configure-deepseek":
        if not sys.stdin.isatty():
            parser.error("请在本人终端交互输入，请勿把密钥写入命令、聊天或日志。")
        if KEY.exists() and input("已有本地配置。输入 YES 才会替换 > ").strip() != "YES":
            print("保留原配置。")
            return
        save_key(KEY, getpass.getpass("输入 DeepSeek API Key（输入不显示）> ").strip())
        print("已保存至本机受限文件。本次未调用 API。使用启动器将启用 DeepSeek，--llm off 可保持离线。")
        return
    if not (ROOT / "web/dist/index.html").is_file():
        parser.error("请在项目根目录先执行 make build。")
    if not 1 <= args.port <= 65535:
        parser.error("端口范围为 1～65535。")
    sys.path.insert(0, str(ROOT))
    configure(os.environ, args.llm)
    if args.llm == "deepseek":
        print("已显式启用 DeepSeek。只提交获准的去标识样本，调用可能产生费用。", flush=True)
    import uvicorn

    uvicorn.run("server.main:app", host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("操作已取消。") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
