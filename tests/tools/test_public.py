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
