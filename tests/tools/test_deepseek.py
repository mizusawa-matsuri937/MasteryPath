"""Only fake transports and throwaway permission counters. Real files are never opened."""

import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import httpx
import pytest

from learning.providers import quota
from learning.providers.chat import Chat
from learning.providers.remote import Endpoint, ProviderError
from tools import deepseek, serve

HOST = "https://api.deepseek.com"
URL = HOST + "/chat/completions"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.sqlite3"
    key = tmp_path / "example" / "user.key"
    monkeypatch.setenv("MP_EVAL_LEDGER", str(ledger))
    monkeypatch.setenv("MP_DEEPSEEK_KEY_FILE", str(key))
    serve.save_key(key, "test-only")
    return ledger


def test_probe_is_opt_in_and_does_not_inherit_other_endpoints(isolated, monkeypatch):
    shell = {
        "MP_EMBED_BASE_URL": "https://example.com",
        "MP_LLM_API_KEY": "untrusted",
        "MP_LLM_MODEL": "unapproved",
        "MP_OCR_BASE_URL": "https://example.com",
    }
    with pytest.raises(SystemExit):
        deepseek.configure_probe(shell)
    assert not isolated.exists()
    quota.create(isolated, 1)
    deepseek.configure_probe(shell)
    assert shell == {
        "MP_REMOTE_ENABLED": "1",
        "MP_LLM_BASE_URL": HOST,
        "MP_LLM_API_KEY": "test-only",
        "MP_LLM_MODEL": "deepseek-flash",
        "MP_EVAL_LEDGER": str(isolated),
    }
    assert quota.status(isolated) == (0, 1)
    quota.charge(isolated, httpx.Request("POST", URL))
    with pytest.raises(SystemExit):
        deepseek.configure_probe({})
    with pytest.raises(FileExistsError):
        quota.create(isolated, 2)
    monkeypatch.setattr(sys, "argv", ["deepseek", "init", "--limit", "2"])
    with pytest.raises(SystemExit):
        deepseek.main()
    assert quota.status(isolated) == (1, 1)


def test_charge_before_network_even_when_provider_fails_or_redirects(isolated):
    quota.create(isolated, 3)
    seen = []

    def handle(request):
        seen.append(request.url.path)
        assert quota.status(isolated)[0] == len(seen)
        if len(seen) == 1:
            raise httpx.ReadTimeout("simulated")
        if len(seen) == 2:
            return httpx.Response(307, headers={"Location": "https://example.com"})
        return httpx.Response(
            200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'
        )

    endpoint = Endpoint(URL, "test-only", True, httpx.MockTransport(handle))
    assert "test-only" not in repr(endpoint)
    for code in ("PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE"):
        with pytest.raises(ProviderError, match=code):
            endpoint.post({}, 0.1)
    assert list(Chat(endpoint, "sample").stream([{"role": "user", "content": "hello"}])) == ["ok"]
    with pytest.raises(ProviderError, match="VERIFICATION_LIMIT"):
        endpoint.post({}, 0.1)
    assert seen == ["/chat/completions"] * 3
    assert quota.status(isolated) == (3, 3)
    assert b"test-only" not in isolated.read_bytes()


def test_parallel_clients_never_overspend_with_slow_readers(isolated):
    quota.create(isolated, 7)
    sent = []

    def handle(request):
        sent.append(request.method)
        return httpx.Response(200, json={"data": []})

    def one(i):
        endpoint = Endpoint(URL, "test-only", True, httpx.MockTransport(handle))
        try:
            with endpoint.client(timeout=1) as client:
                client.get(HOST + ("/v1/models" if i % 2 else "/models"))
            return True
        except ProviderError as exc:
            assert exc.code == "VERIFICATION_LIMIT"
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(one, range(32))) == 7
    assert quota.status(isolated) == (7, 7)
    assert sent == ["GET"] * 7
    with closing(sqlite3.connect(isolated)) as db:
        assert db.execute("SELECT DISTINCT kind FROM calls").fetchall() == [("models",)]


@pytest.mark.parametrize(
    "url",
    [
        "https://api.deepseek.com.example.org/models",
        "http://api.deepseek.com/models",
        "https://name@api.deepseek.com/models",
        HOST + "/models?app=other",
        HOST + "/models#bad",
        HOST + ":444/models",
        HOST + "//models",
        HOST + "/v1//models",
        HOST + "/%6Dodels",
        URL,
        HOST + "/embeddings",
        "http://127.0.0.1/models",
    ],
)
def test_meter_blocks_every_unapproved_route(isolated, url):
    quota.create(isolated, 1)
    with pytest.raises(quota.QuotaError):
        quota.charge(isolated, httpx.Request("GET", url))
    assert quota.status(isolated) == (0, 1)


@pytest.mark.parametrize("invalid", ["symlink", "public", "empty"])
def test_fail_closed_on_ledger_damage(isolated, invalid):
    quota.create(isolated, 1)
    if invalid == "symlink":
        isolated = isolated.with_name("alias").symlink_to(isolated) or isolated.with_name("alias")
    if invalid == "public":
        isolated.chmod(0o644)
    if invalid == "empty":
        isolated.write_bytes(b"")
    with pytest.raises(quota.QuotaError):
        quota.charge(isolated, httpx.Request("POST", URL))


@pytest.mark.parametrize("arguments", [[], ["--llm", "off"]])
def test_serve_cli_offline_mode_is_usable(monkeypatch, tmp_path, arguments):
    monkeypatch.setattr(serve, "ROOT", tmp_path)
    (tmp_path / "web/dist").mkdir(parents=True)
    (tmp_path / "web/dist/index.html").touch()
    monkeypatch.setattr(sys, "argv", ["serve.py", *arguments])
    monkeypatch.setattr(
        serve.os,
        "environ",
        {
            "MP_LLM_API_KEY": "test-only",
            "MP_OCR_PROVIDER": "http",
            "MP_OCR_URL": "https://example.com",
            "MP_EMBED_BASE_URL": "https://example.com",
        },
    )
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: calls.append(kwargs["host"]))
    serve.main()
    assert calls == ["127.0.0.1"]
    assert serve.os.environ == {"MP_REMOTE_ENABLED": "0"}


def test_interactive_launcher_never_discards_explicit_counter(isolated, monkeypatch):
    from tools.launch import child_environment

    monkeypatch.chdir(isolated.parent)
    monkeypatch.setenv("MP_EVAL_LEDGER", isolated.name)
    monkeypatch.setenv("MP_LLM_API_KEY", "untrusted")
    monkeypatch.setenv("MP_OCR_URL", "https://example.com")
    monkeypatch.setenv("MP_EMBED_BASE_URL", "https://example.com")
    env = child_environment()
    assert env["MP_EVAL_LEDGER"] == str(isolated)
    assert not any(k.startswith(("MP_OCR_URL", "MP_LLM_", "MP_EMBED_")) for k in env)
    with pytest.raises(ValueError, match="计数库"):
        serve.configure(env, "deepseek", isolated.with_name("absent"))
    quota.create(isolated, 1)
    quota.charge(isolated, httpx.Request("GET", HOST + "/models"))
    with pytest.raises(ValueError, match="上限"):
        serve.configure(env, "deepseek", isolated.with_name("absent"))
    monkeypatch.setenv("MP_EVAL_LEDGER", "")
    with pytest.raises(RuntimeError):
        child_environment()
