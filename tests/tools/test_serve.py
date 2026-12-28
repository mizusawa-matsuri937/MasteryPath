import os
import stat

import pytest

from tools.serve import configure, save_key


def test_default_does_not_access_or_enable_private_credentials(tmp_path):
    env = {}
    f = tmp_path / ".local/credentials/test.key"
    configure(env, "env", f)
    assert not f.exists() and not env
    with pytest.raises(ValueError):
        configure(env, "deepseek", f)
    save_key(f, "synthetic-input")
    if os.name == "posix":
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    configure(env, "env", f)
    assert not env
    configure(env, "deepseek", f)
    assert env["MP_REMOTE_ENABLED"] == "1"
    assert env["MP_LLM_API_KEY"] == "synthetic-input"
    assert env["MP_LLM_BASE_URL"] == "https://api.deepseek.com"
    if os.name == "posix":
        f.chmod(0o644)
        with pytest.raises(ValueError):
            configure({}, "deepseek", f)


def test_never_pass_remote_credentials_to_local_server(tmp_path):
    env = {"MP_LLM_API_KEY": "synthetic-input", "MP_EMBED_API_KEY": "synthetic-input"}
    with pytest.raises(ValueError):
        configure(env, "local", tmp_path / "none")
    for prefix in ["LLM", "EMBED"]:
        env[f"MP_{prefix}_BASE_URL"] = "http://127.0.0.1:1"
    configure(env, "off", tmp_path / "none")
    assert not any(k.endswith("_KEY") for k in env)
    assert not any(k.endswith("_BASE_URL") for k in env)
    assert env == {"MP_REMOTE_ENABLED": "0"}


def test_reject_injected_lines(tmp_path):
    with pytest.raises(ValueError):
        save_key(tmp_path / "invalid", "first\nsecond")
