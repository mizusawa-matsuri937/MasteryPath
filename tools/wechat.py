"""Local setup for a WeChat development project. Never embed a server secret in a client."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".local" / "credentials"
CLIENT = ROOT / "miniprogram"
COPY_ROOT = ROOT / ".local" / "weixin"
API = "http://127.0.0.1:8000/api/v1"
ID_FILE = "wechat-app-id"
SECRET_FILE = "wechat-app-secret"


def validate_app_id(value: str) -> str:
    if not re.fullmatch(r"wx[0-9a-fA-F]{16}", value):
        raise ValueError("请检查小程序 AppID 的格式。")
    return value


def validate_secret(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value):
        raise ValueError("请核对 AppSecret，勿输入账号密码。")
    return value


def private_directory(directory: Path):
    if directory.is_symlink() or directory.parent.is_symlink():
        raise ValueError("请使用本机独立目录，不能使用链接。")
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if stat.S_IMODE(directory.stat().st_mode) & 0o077:
        raise ValueError("本机目录权限过宽，请限制为仅本人可访问。")


def write_value(path: Path, value: str):
    if path.is_symlink():
        raise ValueError("凭据文件不能是链接。")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="ascii") as tmp:
        tmp.write(value)
    os.replace(tmp.name, path)


def read_value(path: Path):
    if not path.is_file() or path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("缺少受限的开发配置。请在个人终端执行 python3 tools/wechat.py configure。")
    return path.read_text(encoding="ascii").strip()


def configure(directory: Path):
    if not sys.stdin.isatty():
        raise ValueError("请在本人终端交互录入。不要通过聊天、命令行参数或管道提供凭据。")
    private_directory(directory)
    ident = directory / ID_FILE
    secret = directory / SECRET_FILE
    if (ident.exists() or secret.exists()) and input("已有配置，仅输入 YES 才替换 > ") != "YES":
        print("保留原配置。")
        return
    app_id = validate_app_id(getpass.getpass("测试号 AppID（不回显）> ").strip())
    value = getpass.getpass("测试号 AppSecret（不回显，没有可直接回车）> ").strip()
    if value:
        validate_secret(value)
    if secret.exists() and not value:
        raise ValueError("已有密钥不会被清空。如需更换，请同时提供本次测试号的密钥。")
    if secret.is_symlink() or ident.is_symlink():
        raise ValueError("凭据文件不能是链接。")
    # A new ID cannot accidentally be paired with an old secret on interruption.
    if value:
        write_value(secret, app_id + "\n" + value)
    write_value(ident, app_id)
    print("已保存本机受限配置，未发送任何网络请求。")
    if not value:
        print("仅配置开发者工具预览。登录换证需要由测试号提供 AppSecret。")


def endpoint(value: str) -> str:
    value = value.rstrip("/")
    url = urlsplit(value)
    _ = url.port
    if (
        not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or url.path != "/api/v1"
        or any(c.isspace() or c in "\\?#" for c in value)
        or not (
            url.scheme == "https"
            or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))
        )
    ):
        raise ValueError("请填写 HTTPS 服务地址，以 /api/v1 结束。HTTP 仅限本机回环。")
    return value


def prepare(source: Path, target: Path, app_id: str, api: str) -> Path:
    api = endpoint(api)
    if app_id != "touristappid":
        validate_app_id(app_id)
    if source.is_symlink() or not (source / "app.json").is_file():
        raise ValueError("缺少小程序工程。")
    private_directory(target)
    project = Path(tempfile.mkdtemp(prefix="project-", dir=target))
    for path in source.rglob("*"):
        rel = path.relative_to(source)
        if (
            path.is_symlink()
            or not path.is_file()
            or any(n.startswith(".") for n in rel.parts)
            or {"node_modules", "tests", "secrets", "build", "dist"}.intersection(rel.parts)
            or path.suffix.lower()
            not in {".js", ".json", ".wxml", ".wxss", ".wxs", ".png", ".jpg", ".svg", ".ttf"}
            or path.name in ("project.config.json", "project.private.config.json", "config.js")
            and path.parent == source
        ):
            continue
        dest = project / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    cfg = source / "project.config.json"
    if cfg.is_symlink() or not cfg.is_file():
        raise ValueError("缺少受控的工程配置。")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["appid"] = app_id
    if urlsplit(api).hostname in ("localhost", "127.0.0.1"):
        # Development tools only. The checked-in project keeps host verification on.
        data.setdefault("setting", {})["urlCheck"] = False
    if data.get("miniprogramRoot", "./") not in ("", ".", "./"):
        raise ValueError("小程序根目录必须在项目副本内。")
    (project / cfg.name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (project / "config.js").write_text(
        "module.exports = {apiBase: " + json.dumps(api) + "}\n", encoding="utf-8"
    )
    return project


def server_settings(directory: Path) -> dict[str, str]:
    private_directory(directory)
    app_id = validate_app_id(read_value(directory / ID_FILE))
    paired, _, value = read_value(directory / SECRET_FILE).partition("\n")
    if app_id != paired:
        raise ValueError("测试号配置不匹配，请重新录入。")
    return {
        "MP_WECHAT_APP_ID": app_id,
        "MP_WECHAT_APP_SECRET": validate_secret(value),
        "MP_WECHAT_MINIPROGRAM_STATE": "developer",
    }


def serve(port: int, demo: bool):
    if not 1 <= port <= 65535:
        raise ValueError("端口应为 1 至 65535。")
    if not (ROOT / "server/wechat").is_dir():
        raise ValueError("请使用含小程序服务的完整版本。")
    sys.path.insert(0, str(ROOT))
    import uvicorn

    from tools.serve import configure as setup_llm

    setup_llm(os.environ, "off")
    for k in tuple(os.environ):
        if k.startswith("MP_WECHAT_") or k in ("MP_DB", "MP_ALLOWED_HOSTS", "MP_EVAL_LEDGER"):
            os.environ.pop(k)
    private_directory(COPY_ROOT)
    if demo:
        from tools.launch import create_demo

        demo_env = {k: v for k, v in os.environ.items() if not k.startswith("MP_")}
        database = create_demo(demo_env)
    else:
        database = COPY_ROOT / "test-account.sqlite3"
    os.environ["MP_DB"] = str(database)
    os.environ.update(server_settings(PRIVATE))
    print("仅启用本机小程序换证，使用独立测试数据库。生成与消息推送关闭。按 Ctrl+C 停止。", flush=True)
    uvicorn.run("server.main:app", host="127.0.0.1", port=port, access_log=False, log_level="warning")


def main():
    parser = argparse.ArgumentParser(description="小程序开发机配置与隔离预览", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("configure")
    create = sub.add_parser("prepare")
    create.add_argument("--api", default=API)
    create.add_argument("--tourist", action="store_true", help="只构建未登录工程")
    run = sub.add_parser("serve")
    run.add_argument("--port", type=int, default=8000)
    run.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    if args.action == "configure":
        configure(PRIVATE)
    elif args.action == "prepare":
        if not args.tourist:
            private_directory(PRIVATE)
        app_id = "touristappid" if args.tourist else validate_app_id(read_value(PRIVATE / ID_FILE))
        print(prepare(CLIENT, COPY_ROOT, app_id, args.api))
    else:
        serve(args.port, args.demo)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("已取消。") from None
    except (OSError, UnicodeError):
        raise SystemExit("无法打开受限文件。请核对本机权限与字符格式。") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
