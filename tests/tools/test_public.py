import os
import subprocess
from pathlib import Path

import pytest

from tools.check_public import problems


@pytest.mark.parametrize(
    "sample",
    [
        "/" + "Users/" + "example/Documents",
        "/" + "home/" + "example/Desktop",
        "C:" + "\\Users" + "\\test user\\report",
        "sk-" + "X" * 32,
        "Authorization: Bearer " + "d" * 30,
        "MP_LLM_API_KEY=" + "q" * 20,
        '{"appid":"wx' + "a" * 16 + '"}',
    ],
)
def test_private_examples_never_pass(sample, tmp_path):
    p = Path("example.md")
    (tmp_path / p).write_text(sample, encoding="utf-8")
    assert problems(p, tmp_path)


def test_checker_can_check_itself():
    from tools.check_public import ROOT

    assert not problems(Path("tools/check_public.py"), ROOT)


def test_denies_database_and_key_files(tmp_path):
    for name in ("app.sqlite3", "backup.db", ".env", ".env.development", "private.key"):
        (tmp_path / name).touch()
        assert problems(Path(name), tmp_path)


def test_source_archive_build_does_not_require_a_git_index(tmp_path):
    from tools.check_public import working_files

    (tmp_path / "web/node_modules/lib").mkdir(parents=True)
    (tmp_path / "web/node_modules/lib/runtime.js").touch()
    (tmp_path / "web/index.html").touch()
    (tmp_path / "secret.key").touch()
    assert set(working_files(tmp_path)) == {Path("web/index.html"), Path("secret.key")}


def test_worktree_checks_new_files_and_distinguishes_removed_files(tmp_path, monkeypatch):
    from tools.check_public import working_files

    # Isolate this scratch repository even when the parent process uses an alternate index.
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    git("init", "-q")
    (tmp_path / ".gitignore").write_text(".local/\n")
    (tmp_path / "old.md").write_text("obsolete")
    (tmp_path / "kept.md").write_text("existing")
    git("add", ".gitignore", "old.md", "kept.md")
    (tmp_path / "old.md").unlink()
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/config.json").write_text("{}")
    (tmp_path / "new file.md").write_text("sk-" + "x" * 32)
    assert set(working_files(tmp_path)) == {Path(".gitignore"), Path("kept.md"), Path("new file.md")}
    assert problems(Path("new file.md"), tmp_path)
    assert problems(Path("old.md"), tmp_path) == ["交付文件缺失"]
