"""Scan the public deliverable without printing file contents or inspecting local credentials."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]

PRIVATE_DIRS = {".local", ".venv", "backups", "uploads", "secrets", ".private", ".aws", ".codex"}
BLOCKED = {
    ".db",
    ".pem",
    ".key",
    ".crt",
    ".p12",
    ".jks",
    ".keystore",
    ".wav",
    ".mp3",
    ".mp4",
    ".zip",
    ".gguf",
    ".safetensors",
    ".docx",
    ".pptx",
    ".xls",
    ".pdf",
    ".log",
    ".har",
    ".pfx",
}
TEXT = {
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".lock",
    ".html",
    ".sql",
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".css",
    ".svg",
    ".yml",
    ".yaml",
    ".sh",
    ".wxml",
    ".wxss",
    ".cjs",
    ".xml",
    ".command",
    ".example",
    ".service",
    ".timer",
    ".conf",
    ".ini",
    ".cfg",
    ".jsonl",
}
CHECKS = {
    "开发机绝对路径": re.compile(r"(?i)(?:/(?:Users|home)/[\w.-]+/|[a-z]:\\Users\\[\w .-]+\\)"),
    "私钥": re.compile(r"-----BEGIN (?:\w+ )?PRIVATE KEY-----"),
    "疑似密钥": re.compile(
        r"\b(?:sk-(?:proj-)?[a-zA-Z0-9_-]{20,}|gh[opusr]_[a-zA-Z0-9]{30,}|github_pat_[a-zA-Z0-9_]{40,})"
    ),
    "内嵌认证信息": re.compile(
        r"https?://[^\s/:@]+:[^\s/@]+@|(?i:authorization\W{1,8}bearer +[a-z0-9_.-]{24,})"
    ),
    "疑似凭据赋值": re.compile(
        r"""(?im)^\s*(?:export\s+|Environment\s*=\s*['"]?)?(?:MP_\w+_(?:KEY|SECRET|PASSWORD|TOKEN)|DEEPSEEK_API_KEY)\s*=\s*['"]?[A-Za-z0-9_.-]{16,}"""
    ),
    "真实小程序标识": re.compile(r"""["']appid["']\s*:\s*["']wx[0-9a-f]{16}["']""", re.IGNORECASE),
}
EXCEL = Path("fixtures/m3/question-bank-template.xlsx")


def problems(path: Path, root: Path) -> list[str]:
    target = root / path
    if (
        path.is_absolute()
        or ".." in path.parts
        or target.is_symlink()
        or root not in target.resolve().parents
    ):
        return ["目录边界异常"]
    if not target.is_file():
        return ["交付文件缺失"]
    if (
        PRIVATE_DIRS.intersection(path.parts)
        or path.name == "project.private.config.json"
        or (path.name.startswith(".env") and path.name != ".env.example")
        or ".sqlite" in path.name
        or path.suffix.lower() in BLOCKED
        or (path.suffix.lower() == ".xlsx" and path != EXCEL)
    ):
        return ["受限文件类型或目录"]
    if target.stat().st_size > 8 * 1024**2:
        return ["大文件需独立核查"]
    if path == EXCEL:
        with ZipFile(target) as z:
            if any(n.startswith("xl/externalLinks/") or n.endswith(".bin") for n in z.namelist()):
                return ["模板含外部引用或二进制嵌入"]
            text = "\n".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))
    elif path.suffix.lower() in TEXT or not path.suffix:
        text = target.read_text(encoding="utf-8")
    else:
        # Photographs and diagrams also require a separate visual inspection.
        return []
    return [reason for reason, check in CHECKS.items() if check.search(text)]


def working_files(root: Path) -> list[Path]:
    """Scan the current worktree, including new files that haven't been staged."""
    if (root / ".git").exists():
        def files(*options: str) -> set[Path]:
            raw = subprocess.check_output(["git", "ls-files", "-z", *options], cwd=root)
            return {Path(os.fsdecode(name)) for name in raw.split(b"\0") if name}

        current = files("--cached", "--others", "--exclude-standard")
        return sorted(current - files("--deleted"))
    generated = {
        ".venv",
        ".local",
        "node_modules",
        "dist",
        "__pycache__",
        ".cache",
        ".pytest_cache",
        ".ruff_cache",
        "playwright-report",
        "test-results",
    }
    result = []
    for folder, subdirs, names in os.walk(root):
        subdirs[:] = [d for d in subdirs if d not in generated]
        result.extend((Path(folder) / name).relative_to(root) for name in names)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, help="检查已解压的交付树，默认检查工作区内受控和新增未忽略文件")
    options = parser.parse_args()
    if options.archive:
        root = options.archive.resolve(strict=True)
        paths = [p.relative_to(root) for p in root.rglob("*") if p.is_file() or p.is_symlink()]
    else:
        root = ROOT
        paths = working_files(root)
    if not paths:
        raise SystemExit("没有找到交付文件")
    failures = [(p, reason) for p in paths for reason in problems(p, root)]
    for p, reason in failures[:25]:
        print(f"{p} · {reason}")
    print(f"检查 {len(paths)} 个文件，发现 {len(failures)} 项需处理。图片和证据仍须目视复核。")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
