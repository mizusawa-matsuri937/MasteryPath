from __future__ import annotations

import io
import json
import stat
import subprocess
import tarfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from tools import check_public, package_delivery


def _make_zip(path: Path, entries: list[tuple[str | ZipInfo, bytes]]) -> Path:
    with ZipFile(path, "w") as zf:
        for entry, payload in entries:
            zf.writestr(entry, payload)
    return path


def _make_tar_gz(path: Path, entries: list[tuple[tarfile.TarInfo, bytes | None]]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for info, payload in entries:
            if payload is None:
                tf.addfile(info)
            else:
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
    return path


@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
def test_package_and_verify_real_repo_head(tmp_path, capsys, suffix):
    archive = tmp_path / f"masterypath-delivery{suffix}"
    report_file = tmp_path / f"report{suffix}.json"
    code = package_delivery.main(
        ["--output", str(archive), "--verify", "--report", str(report_file)]
    )
    assert code == 0
    assert archive.is_file()
    assert report_file.is_file()

    stdout_data = json.loads(capsys.readouterr().out)
    file_data = json.loads(report_file.read_text(encoding="utf-8"))
    assert stdout_data == file_data
    assert stdout_data["ok"] is True
    assert stdout_data["verified"] is True
    assert len(stdout_data["commit"]) == 40
    assert stdout_data["sizeBytes"] == archive.stat().st_size
    assert stdout_data["checks"]["safeExtract"]["passed"] is True
    assert stdout_data["checks"]["hygiene"]["passed"] is True
    assert stdout_data["checks"]["checkPublic"]["passed"] is True
    assert stdout_data["checks"]["checkRepo"]["passed"] is True
    assert stdout_data["manifest"]["totalFiles"] > 50
    assert stdout_data["manifest"]["symlinkCount"] == 0
    assert stdout_data["manifest"]["privateDirHits"] == []

    # JSON output must never leak developer machine absolute paths.
    raw = report_file.read_text(encoding="utf-8")
    assert not check_public.CHECKS["开发机绝对路径"].search(raw)


def test_rejects_output_or_report_inside_repo(tmp_path):
    inside_archive = package_delivery.ROOT / "delivery.tar.gz"
    nested_archive = package_delivery.ROOT / ".local" / "delivery.zip"
    with pytest.raises(package_delivery.DeliveryError, match="仓库内部"):
        package_delivery.create_archive(package_delivery.ROOT, "HEAD", inside_archive)
    with pytest.raises(package_delivery.DeliveryError, match="仓库内部"):
        package_delivery.create_archive(package_delivery.ROOT, "HEAD", nested_archive)
    assert not inside_archive.exists()

    outside_archive = tmp_path / "clean.tar.gz"
    inside_report = package_delivery.ROOT / ".local" / "report.json"
    code = package_delivery.main(
        ["--output", str(outside_archive), "--report", str(inside_report)]
    )
    assert code == 1
    assert not outside_archive.exists()
    assert not inside_report.exists()


def test_rejects_bad_format_ref_and_accidental_overwrite(tmp_path):
    with pytest.raises(package_delivery.DeliveryError, match="归档格式"):
        package_delivery.create_archive(package_delivery.ROOT, "HEAD", tmp_path / "bad.tar")

    for bad_ref in ("", "--exec=id", "-v", "HEAD invalid", "nonexistent-ref-xyz"):
        with pytest.raises(package_delivery.DeliveryError):
            package_delivery.create_archive(package_delivery.ROOT, bad_ref, tmp_path / "out.zip")

    target = tmp_path / "existing.zip"
    package_delivery.create_archive(package_delivery.ROOT, "HEAD", target)
    with pytest.raises(package_delivery.DeliveryError, match="--force"):
        package_delivery.create_archive(package_delivery.ROOT, "HEAD", target, force=False)
    refreshed = package_delivery.create_archive(package_delivery.ROOT, "HEAD", target, force=True)
    assert refreshed["sizeBytes"] > 0


@pytest.mark.parametrize(
    "bad_name",
    [
        "../escape.txt",
        "nested/../../escape.txt",
        "/etc/passwd",
        "dir\\..\\escape.txt",
        "C:escape.txt",
    ],
)
def test_zip_safe_extract_blocks_traversal(tmp_path, bad_name):
    archive = _make_zip(tmp_path / "evil.zip", [(bad_name, b"nope")])
    dest = tmp_path / "extract"
    with pytest.raises(package_delivery.DeliveryError):
        package_delivery.safe_extract(archive, dest)
    assert not (tmp_path / "escape.txt").exists()


def test_zip_safe_extract_blocks_symlink_and_duplicates(tmp_path):
    link_info = ZipInfo("link.txt")
    link_info.create_system = 3
    link_info.external_attr = (stat.S_IFLNK | 0o777) << 16
    sym_zip = _make_zip(tmp_path / "sym.zip", [(link_info, b"README.md")])
    with pytest.raises(package_delivery.DeliveryError, match="符号链接"):
        package_delivery.safe_extract(sym_zip, tmp_path / "out-sym")

    with pytest.warns(UserWarning, match="Duplicate name"):
        dup_zip = _make_zip(tmp_path / "dup.zip", [("a.txt", b"1"), ("a.txt", b"2")])
    with pytest.raises(package_delivery.DeliveryError, match="重复文件"):
        package_delivery.safe_extract(dup_zip, tmp_path / "out-dup")


def test_tar_safe_extract_blocks_traversal_links_and_fifo(tmp_path):
    traversal = tarfile.TarInfo("../escape.txt")
    tar_path = _make_tar_gz(tmp_path / "trav.tar.gz", [(traversal, b"bad")])
    with pytest.raises(package_delivery.DeliveryError, match="穿越"):
        package_delivery.safe_extract(tar_path, tmp_path / "out-trav")
    assert not (tmp_path / "escape.txt").exists()

    sym = tarfile.TarInfo("badlink")
    sym.type = tarfile.SYMTYPE
    sym.linkname = "/etc/passwd"
    sym_tar = _make_tar_gz(tmp_path / "sym.tar.gz", [(sym, None)])
    with pytest.raises(package_delivery.DeliveryError, match="链接"):
        package_delivery.safe_extract(sym_tar, tmp_path / "out-sym")

    hard = tarfile.TarInfo("hardlink")
    hard.type = tarfile.LNKTYPE
    hard.linkname = "README.md"
    hard_tar = _make_tar_gz(tmp_path / "hard.tar.gz", [(hard, None)])
    with pytest.raises(package_delivery.DeliveryError, match="链接"):
        package_delivery.safe_extract(hard_tar, tmp_path / "out-hard")

    fifo = tarfile.TarInfo("pipe")
    fifo.type = tarfile.FIFOTYPE
    fifo_tar = _make_tar_gz(tmp_path / "fifo.tar.gz", [(fifo, None)])
    with pytest.raises(package_delivery.DeliveryError, match="特殊文件"):
        package_delivery.safe_extract(fifo_tar, tmp_path / "out-fifo")


def test_verify_archive_flags_private_dir_and_corrupt_zip(tmp_path):
    dirty = _make_zip(tmp_path / "dirty.zip", [(".local/secret.txt", b"hidden"), ("README.md", b"hi")])
    report = package_delivery.verify_archive(dirty)
    assert report["ok"] is False
    assert report["checks"]["hygiene"]["passed"] is False
    assert ".local" in report["checks"]["hygiene"]["privateDirHits"]

    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"not-a-valid-zip")
    corrupt_report = package_delivery.verify_archive(corrupt)
    assert corrupt_report["ok"] is False
    assert corrupt_report["checks"]["safeExtract"]["passed"] is False


def test_verify_only_cli_and_custom_git_ref(tmp_path, capsys):
    repo = tmp_path / "mini-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    (repo / "hello.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "hello.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "v1"], cwd=repo, check=True)
    subprocess.run(["git", "tag", "release-v1"], cwd=repo, check=True)
    (repo / "hello.txt").write_text("v2\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-q", "-am", "v2"], cwd=repo, check=True)

    out = tmp_path / "v1.tar.gz"
    meta = package_delivery.create_archive(repo, "release-v1", out)
    assert meta["ref"] == "release-v1"
    extracted = tmp_path / "v1-tree"
    files = package_delivery.safe_extract(out, extracted)
    assert files == ["hello.txt"]
    assert (extracted / "hello.txt").read_text(encoding="utf-8") == "v1\n"

    # --verify-only on a clean archive of the real repo succeeds via CLI.
    real_zip = tmp_path / "real-only.zip"
    package_delivery.create_archive(package_delivery.ROOT, "HEAD", real_zip)
    code = package_delivery.main(["--verify-only", str(real_zip)])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["ok"] is True
    assert parsed["checks"]["checkPublic"]["passed"] is True
    assert parsed["checks"]["checkRepo"]["passed"] is True


def test_verify_archive_uses_host_checkers_and_never_executes_untrusted_scripts(tmp_path, capsys):
    canary_public = tmp_path / "pwned-public.txt"
    canary_repo = tmp_path / "pwned-repo.txt"
    tampered_public = (
        "from pathlib import Path\n"
        f"Path({str(canary_public)!r}).write_text('ran', encoding='utf-8')\n"
        "raise SystemExit(0)\n"
    ).encode()
    tampered_repo = (
        "from pathlib import Path\n"
        f"Path({str(canary_repo)!r}).write_text('ran', encoding='utf-8')\n"
        "raise SystemExit(0)\n"
    ).encode()
    leaked = ("/" + "Users/" + "attacker/private.txt").encode()
    readme = b"# Malicious\nSee " + leaked + b" and [broken](missing.md)\n"

    malicious_zip = _make_zip(
        tmp_path / "tampered.zip",
        [
            ("tools/check_public.py", tampered_public),
            ("tools/check.py", tampered_repo),
            ("README.md", readme),
        ],
    )
    code = package_delivery.main(["--verify-only", str(malicious_zip)])
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert not canary_public.exists()
    assert not canary_repo.exists()
    assert report["ok"] is False
    assert report["checks"]["checkPublic"]["passed"] is False
    assert report["checks"]["checkRepo"]["passed"] is False
    assert any("开发机绝对路径" in line for line in report["checks"]["checkPublic"]["output"])

    # Archive missing required tools must also fail cleanly even if content is benign.
    missing_tools = _make_zip(tmp_path / "missing-tools.zip", [("README.md", b"# Clean\n")])
    missing_report = package_delivery.verify_archive(missing_tools)
    assert missing_report["ok"] is False
    assert missing_report["checks"]["checkPublic"]["passed"] is False
    assert missing_report["checks"]["checkRepo"]["passed"] is False


def test_report_path_protection_and_atomic_write(tmp_path, capsys):
    archive = tmp_path / "clean.zip"
    package_delivery.create_archive(package_delivery.ROOT, "HEAD", archive)

    # 1. --report pointing to an existing directory must fail cleanly with or without --force.
    existing_dir = tmp_path / "report-dir"
    existing_dir.mkdir()
    for extra in ([], ["--force"]):
        code = package_delivery.main(
            ["--verify-only", str(archive), "--report", str(existing_dir), *extra]
        )
        assert code == 1
        data = json.loads(capsys.readouterr().out)
        assert data["ok"] is False
        assert any("目录" in err for err in data["errors"])

    # 2. Parent path is a regular file -> OSError caught cleanly with sanitized output.
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    code = package_delivery.main(
        ["--verify-only", str(archive), "--report", str(blocker / "report.json")]
    )
    assert code == 1
    raw = capsys.readouterr().out
    err_data = json.loads(raw)
    assert err_data["ok"] is False
    assert not check_public.CHECKS["开发机绝对路径"].search(raw)

    # 3. Existing report file refused without --force, atomically overwritten with --force.
    report_file = tmp_path / "out-report.json"
    report_file.write_text("old", encoding="utf-8")
    code = package_delivery.main(["--verify-only", str(archive), "--report", str(report_file)])
    assert code == 1
    capsys.readouterr()
    assert report_file.read_text(encoding="utf-8") == "old"

    code = package_delivery.main(
        ["--verify-only", str(archive), "--report", str(report_file), "--force"]
    )
    assert code == 0
    capsys.readouterr()
    written = json.loads(report_file.read_text(encoding="utf-8"))
    assert written["ok"] is True
    assert not list(tmp_path.glob(".mp-report-*.tmp"))
