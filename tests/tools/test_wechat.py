"""Development package safety. Synthetic inputs only. Do not connect to WeChat."""

import json
import stat
from types import SimpleNamespace

import pytest

from tools import wechat


def test_scoped_development_copy_excludes_secrets_and_user_files(tmp_path, monkeypatch, capsys):
    private = tmp_path / ".local/credentials"
    fake_id = "wx" + "a" * 16
    fake_secret = "example-not-a-credential"
    answers = iter([fake_id, fake_secret])
    monkeypatch.setattr(wechat.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(wechat.getpass, "getpass", lambda _: next(answers))
    wechat.configure(private)
    output = capsys.readouterr().out
    assert fake_id not in output and fake_secret not in output
    assert stat.S_IMODE(private.stat().st_mode) == 0o700
    for item in private.iterdir():
        assert stat.S_IMODE(item.stat().st_mode) == 0o600
    assert wechat.server_settings(private)["MP_WECHAT_APP_SECRET"] == fake_secret
    project = tmp_path / "src"
    project.mkdir()
    for name in ("app.json", "project.config.json"):
        (project / name).write_text("{}")
    (project / "project.private.config.json").write_text(fake_secret)
    (project / "config.js").write_text("module.exports={}")
    (project / "lib.js").symlink_to(private / wechat.SECRET_FILE)
    (project / "page.wxml").write_text("<view>学习</view>")
    (project / ".env").write_text(fake_secret)
    copy = wechat.prepare(project, tmp_path / ".local/mini", fake_id, wechat.API)
    assert {x.name for x in copy.iterdir()} == {
        "app.json",
        "project.config.json",
        "config.js",
        "page.wxml",
    }
    assert json.loads((copy / "project.config.json").read_text())["appid"] == fake_id
    assert not any(fake_secret in p.read_text() for p in copy.iterdir())
    assert wechat.API in (copy / "config.js").read_text()
    assert (project / "project.config.json").read_text() == "{}"
    (private / wechat.ID_FILE).write_text("wx" + "b" * 16)
    with pytest.raises(ValueError, match="不匹配"):
        wechat.server_settings(private)


@pytest.mark.parametrize(
    "url",
    [
        "http://private.example/api/v1",
        "https://somebody@demo.example/api/v1",
        "https://demo.example/api/v1?a=b",
        "https://demo.example/api/v1#123",
        "javascript:void(0)",
        "file:///api/v1",
    ],
)
def test_invalid_endpoint_rejected(url):
    with pytest.raises(ValueError):
        wechat.endpoint(url)


def test_protected_directory_and_manual_input_only(tmp_path, monkeypatch):
    target = tmp_path / "client"
    target.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        wechat.private_directory(target)
    monkeypatch.setattr(wechat.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(ValueError):
        wechat.configure(tmp_path / "credentials")
    assert wechat.endpoint("https://demo.example/api/v1/") == "https://demo.example/api/v1"
