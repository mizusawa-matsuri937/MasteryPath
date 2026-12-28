"""Export a clean Git source archive and verify its hygiene in an isolated temp directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

try:
    from tools.check_public import PRIVATE_DIRS as _PUBLIC_PRIVATE_DIRS
except ImportError:
    from check_public import PRIVATE_DIRS as _PUBLIC_PRIVATE_DIRS

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_DIRS = frozenset(_PUBLIC_PRIVATE_DIRS) | {".git", "node_modules"}
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SUBPROCESS_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")


class DeliveryError(ValueError):
    """Raised when packaging arguments, archive format, or extraction boundaries are unsafe."""


def archive_format(path: Path) -> str:
    lower = path.name.lower()
    if lower.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if lower.endswith(".zip"):
        return "zip"
    raise DeliveryError("仅支持 .tar.gz、.tgz 或 .zip 归档格式。")


def _validate_ref(ref: str) -> str:
    cleaned = ref.strip()
    if not cleaned or cleaned.startswith("-") or any(c.isspace() or c == "\x00" for c in cleaned):
        raise DeliveryError("Git 引用格式无效，禁止以 '-' 开头或包含空白字符。")
    return cleaned


def _git_toplevel(repo: Path) -> Path:
    resolved = repo.resolve(strict=True)
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=resolved,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise DeliveryError("指定目录不是有效的 Git 仓库。")
    return Path(result.stdout.strip()).resolve(strict=True)


def _ensure_outside_repo(target: Path, repo_root: Path, label: str) -> Path:
    resolved = target.resolve()
    if resolved == repo_root or repo_root in resolved.parents:
        raise DeliveryError(f"{label}不能位于代码仓库内部，请指定仓库外的受控目录。")
    return resolved


def resolve_commit(repo: Path, ref: str) -> str:
    safe_ref = _validate_ref(ref)
    result = subprocess.run(
        ["git", "rev-parse", "--verify", f"{safe_ref}^{{commit}}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise DeliveryError(f"无法解析 Git 引用：{safe_ref}")
    return result.stdout.strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_archive(repo: Path, ref: str, output: Path, *, force: bool = False) -> dict:
    repo_root = _git_toplevel(repo)
    fmt = archive_format(output)
    out_path = _ensure_outside_repo(output, repo_root, "压缩包输出路径")
    if out_path.exists() and not force:
        raise DeliveryError("目标压缩包已存在，如需覆盖请显式传入 --force。")
    if out_path.is_dir():
        raise DeliveryError("压缩包输出路径不能是目录。")
    commit = resolve_commit(repo_root, ref)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".mp-archive-", suffix=".tmp", dir=out_path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        result = subprocess.run(
            ["git", "archive", f"--format={fmt}", f"--output={tmp_path}", commit],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise DeliveryError(f"git archive 执行失败：{result.stderr.strip() or result.returncode}")
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return {
        "archiveName": out_path.name,
        "format": fmt,
        "ref": ref,
        "commit": commit,
        "sizeBytes": out_path.stat().st_size,
        "sha256": sha256_file(out_path),
    }


def _validate_member_path(raw_name: str, *, is_dir: bool) -> PurePosixPath | None:
    if not raw_name or "\x00" in raw_name:
        raise DeliveryError("归档成员路径为空或包含空字节。")
    if "\\" in raw_name:
        raise DeliveryError(f"归档成员路径包含非法反斜杠：{raw_name}")
    if raw_name.startswith("/"):
        raise DeliveryError(f"检测到绝对路径穿越：{raw_name}")
    stripped = raw_name.rstrip("/")
    if not stripped or stripped == ".":
        if is_dir:
            return None
        raise DeliveryError(f"非法归档文件路径：{raw_name}")
    parts = [part for part in stripped.split("/") if part and part != "."]
    if not parts:
        if is_dir:
            return None
        raise DeliveryError(f"非法归档文件路径：{raw_name}")
    if _DRIVE_RE.match(parts[0]):
        raise DeliveryError(f"检测到盘符绝对路径：{raw_name}")
    if any(part == ".." for part in parts):
        raise DeliveryError(f"检测到目录穿越路径：{raw_name}")
    return PurePosixPath(*parts)


def _target_inside(dest_resolved: Path, rel: PurePosixPath) -> Path:
    target = (dest_resolved / Path(*rel.parts)).resolve()
    if dest_resolved not in target.parents:
        raise DeliveryError(f"解压目标超出隔离根目录：{rel.as_posix()}")
    return target


def safe_extract(archive_path: Path, dest: Path) -> list[str]:
    """Extract a .tar.gz/.tgz or .zip archive into dest, rejecting traversal and special entries."""
    fmt = archive_format(archive_path)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve(strict=True)
    extracted: list[str] = []
    seen_files: set[PurePosixPath] = set()

    if fmt == "tar.gz":
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise DeliveryError(f"归档包含禁止的链接条目：{member.name}")
                if not (member.isfile() or member.isdir()):
                    raise DeliveryError(f"归档包含禁止的特殊文件类型：{member.name}")
                rel = _validate_member_path(member.name, is_dir=member.isdir())
                if rel is None:
                    continue
                target = _target_inside(dest_resolved, rel)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if rel in seen_files:
                    raise DeliveryError(f"归档包含重复文件路径：{rel.as_posix()}")
                seen_files.add(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tf.extractfile(member)
                if source is None:
                    raise DeliveryError(f"无法读取归档文件内容：{member.name}")
                with source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
                os.chmod(target, 0o755 if (member.mode & 0o111) else 0o644)
                extracted.append(rel.as_posix())
    else:
        with ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                unix_mode = info.external_attr >> 16
                file_type = stat.S_IFMT(unix_mode)
                if stat.S_ISLNK(unix_mode):
                    raise DeliveryError(f"归档包含禁止的符号链接：{info.filename}")
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise DeliveryError(f"归档包含禁止的特殊文件类型：{info.filename}")
                is_dir = info.is_dir() or file_type == stat.S_IFDIR
                rel = _validate_member_path(info.filename, is_dir=is_dir)
                if rel is None:
                    continue
                target = _target_inside(dest_resolved, rel)
                if is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if rel in seen_files:
                    raise DeliveryError(f"归档包含重复文件路径：{rel.as_posix()}")
                seen_files.add(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
                if unix_mode:
                    os.chmod(target, 0o755 if (unix_mode & 0o111) else 0o644)
                extracted.append(rel.as_posix())
    return sorted(extracted)


def inspect_tree(root: Path) -> dict:
    resolved = root.resolve(strict=True)
    total_files = 0
    total_bytes = 0
    symlink_paths: list[str] = []
    private_dir_hits: list[str] = []
    top_level: Counter[str] = Counter()
    extensions: Counter[str] = Counter()

    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(resolved)
        for name in list(dirnames):
            candidate = current / name
            rel = (rel_dir / name).as_posix()
            if candidate.is_symlink():
                symlink_paths.append(rel)
                dirnames.remove(name)
            elif name in FORBIDDEN_DIRS:
                private_dir_hits.append(rel)
        for name in filenames:
            candidate = current / name
            rel_path = rel_dir / name
            rel = rel_path.as_posix()
            if candidate.is_symlink():
                symlink_paths.append(rel)
                continue
            if FORBIDDEN_DIRS.intersection(rel_path.parts):
                private_dir_hits.append(rel)
            total_files += 1
            total_bytes += candidate.stat().st_size
            top_level[rel_path.parts[0]] += 1
            ext = candidate.suffix.lower() or "(no-ext)"
            extensions[ext] += 1

    return {
        "totalFiles": total_files,
        "totalBytes": total_bytes,
        "symlinkCount": len(symlink_paths),
        "symlinks": sorted(symlink_paths),
        "privateDirHits": sorted(set(private_dir_hits)),
        "topLevelCounts": dict(sorted(top_level.items())),
        "extensions": dict(sorted(extensions.items())),
    }


def _clean_env() -> dict[str, str]:
    return {k: os.environ[k] for k in _SUBPROCESS_ENV_KEYS if k in os.environ}


def _sanitize_output(text: str, root: Path) -> list[str]:
    root_str = str(root.resolve())
    lines = [line.strip().replace(root_str, "<archive-root>") for line in text.splitlines() if line.strip()]
    return lines[:30]


def _run_tool(script: Path, args: list[str], cwd: Path) -> dict:
    if not script.is_file():
        return {"passed": False, "exitCode": -1, "output": [f"缺少校验脚本：{script.name}"]}
    result = subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    combined = "\n".join(part for part in (result.stdout, result.stderr) if part)
    return {
        "passed": result.returncode == 0,
        "exitCode": result.returncode,
        "output": _sanitize_output(combined, cwd),
    }


def verify_archive(archive_path: Path) -> dict:
    resolved_archive = archive_path.resolve(strict=True)
    fmt = archive_format(resolved_archive)
    report: dict = {
        "archiveName": resolved_archive.name,
        "format": fmt,
        "sizeBytes": resolved_archive.stat().st_size,
        "sha256": sha256_file(resolved_archive),
        "verified": True,
        "checks": {},
        "manifest": None,
        "errors": [],
        "ok": False,
    }
    with tempfile.TemporaryDirectory(prefix="mp-delivery-verify-") as staging:
        dest = Path(staging)
        try:
            safe_extract(resolved_archive, dest)
        except (DeliveryError, BadZipFile, tarfile.TarError, OSError) as exc:
            report["errors"].append(str(exc))
            report["checks"]["safeExtract"] = {"passed": False, "error": str(exc)}
            return report
        report["checks"]["safeExtract"] = {"passed": True}
        manifest = inspect_tree(dest)
        report["manifest"] = manifest
        hygiene_ok = manifest["symlinkCount"] == 0 and not manifest["privateDirHits"]
        report["checks"]["hygiene"] = {
            "passed": hygiene_ok,
            "symlinkCount": manifest["symlinkCount"],
            "privateDirHits": manifest["privateDirHits"],
        }
        public_check = _run_tool(
            dest / "tools" / "check_public.py", ["--archive", str(dest)], dest
        )
        repo_check = _run_tool(dest / "tools" / "check.py", [], dest)
        report["checks"]["checkPublic"] = public_check
        report["checks"]["checkRepo"] = repo_check
        if not hygiene_ok:
            report["errors"].append("解压目录包含私密目录或符号链接。")
        if not public_check["passed"]:
            report["errors"].append("tools/check_public.py --archive 未通过。")
        if not repo_check["passed"]:
            report["errors"].append("tools/check.py 未通过。")
        report["ok"] = hygiene_ok and public_check["passed"] and repo_check["passed"]
    return report


def run(args: argparse.Namespace) -> dict:
    if args.verify_only:
        return verify_archive(args.verify_only)
    packaged = create_archive(args.repo, args.ref, args.output, force=args.force)
    if args.verify:
        verified = verify_archive(args.output)
        verified["ref"] = packaged["ref"]
        verified["commit"] = packaged["commit"]
        return verified
    return {
        **packaged,
        "verified": False,
        "checks": {},
        "manifest": None,
        "errors": [],
        "ok": True,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="基于 git archive 导出干净源代码交付包，并可选在临时隔离目录执行全量校验。"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("-o", "--output", type=Path, help="仓库外的输出压缩包路径（.tar.gz/.tgz/.zip）")
    mode.add_argument("--verify-only", type=Path, help="仅对现有压缩包执行安全解压与公开交付校验")
    parser.add_argument("--ref", default="HEAD", help="导出的 Git 引用，默认 HEAD")
    parser.add_argument("--repo", type=Path, default=ROOT, help="Git 仓库根目录，默认当前仓库")
    parser.add_argument("--verify", action="store_true", help="导出后解压到临时干净目录执行自动校验")
    parser.add_argument("--report", type=Path, help="可选将 JSON 报告写入仓库外文件")
    parser.add_argument("--force", action="store_true", help="允许覆盖已存在的输出压缩包或报告文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.report:
            repo_root = _git_toplevel(args.repo)
            report_path = _ensure_outside_repo(args.report, repo_root, "报告输出路径")
            if report_path.exists() and not args.force:
                raise DeliveryError("目标报告文件已存在，如需覆盖请显式传入 --force。")
        result = run(args)
    except (DeliveryError, OSError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    print(payload)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(payload + "\n", encoding="utf-8")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
