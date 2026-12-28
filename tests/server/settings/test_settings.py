"""临时库中的合成账号。使用实际会话、管理员校验和审计端口。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Barrier
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from learning.providers.remote import ProviderError
from server.context import COOKIE_NAME, Services, session_hash
from server.db import Database
from server.http import install_error_handlers
from server.migrate import migrate
from server.settings import chat, index_options, router, values
from server.settings.models import Deployment

URL = "/api/v1/admin/settings"
DEFAULTS = {
    "loginAttempts": 5,
    "lockMinutes": 15,
    "coachSteps": 12,
    "masteryThreshold": 0.8,
    "model": None,
    "chunkSize": 800,
    "chunkOverlap": 80,
}


def change(revision=1, reason="调整教学参数", **changes):
    return {"revision": revision, "values": DEFAULTS | changes, "reason": reason}


@pytest.fixture
def lab(tmp_path, clock, monkeypatch):
    for key in (
        "MP_LLM_MODEL",
        "MP_LLM_MODELS",
        "MP_LLM_BASE_URL",
        "MP_LLM_API_KEY",
        "MP_REMOTE_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)
    store = Database(tmp_path / "settings.sqlite3")
    migrate(store)
    tokens = {role: token_urlsafe(32) for role in ("guest", "member", "admin")}
    with store.transaction(write=True) as db:
        db.executemany("INSERT INTO learners VALUES (?,1)", [("admin",), ("member",), ("guest",)])
        db.execute(
            """INSERT INTO accounts(id,learner_id,username,display_name,is_admin,created_at)
               VALUES('a','admin','manager','合成管理员',1,1),('b','member','member','合成成员',0,1)"""
        )
        db.execute(
            "INSERT INTO sessions VALUES (?,'guest',1,?)",
            (session_hash(tokens["guest"]), clock.now + 60_000),
        )
        db.executemany(
            """INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at)
               VALUES(?,?,1,?)""",
            [
                (session_hash(tokens[role]), uid, clock.now + 60_000)
                for role, uid in [("admin", "a"), ("member", "b")]
            ],
        )
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(router, prefix="/api/v1")
    app.state.services = Services(store, object(), clock)
    with TestClient(app) as client:

        def use(role):
            client.cookies.clear()
            client.cookies.set(COOKIE_NAME, tokens[role])

        use("admin")
        yield SimpleNamespace(store=store, client=client, use=use)


def events(lab):
    with lab.store.transaction() as db:
        return db.execute("SELECT * FROM audit_events ORDER BY rowid").fetchall()


def test_defaults_save_reopen_and_restore(lab, clock):
    response = lab.client.get(URL).json()
    assert response == {"revision": 1, "values": DEFAULTS, "defaults": DEFAULTS, "models": []}
    request = change(
        loginAttempts=1,
        lockMinutes=1440,
        coachSteps=1,
        masteryThreshold=1,
        chunkSize=4000,
        chunkOverlap=3999,
        reason="  调整教学参数  ",
    )
    saved = lab.client.put(URL, json=request)
    assert saved.status_code == 200
    assert saved.json() == {**response, "values": request["values"], "revision": 2}
    assert lab.client.get(URL).json() == saved.json()
    assert migrate(lab.store) == []
    with lab.store.transaction() as db:
        assert values(db) == request["values"]
        assert index_options(db) == {"chunk_size": 4000, "overlap": 3999}
        assert chat(db).model == ""
    assert lab.client.put(URL, json={**request, "revision": 2}).json() == saved.json()
    assert len(events(lab)) == 1
    restore = {"revision": 2, "values": saved.json()["defaults"], "reason": "恢复默认"}
    assert lab.client.put(URL, json=restore).json() == {**response, "revision": 3}
    first, second = events(lab)
    assert first["actor_id"] == "a" and first["created_at"] == clock.now
    assert first["action"] == "SETTINGS_CHANGED" and first["reason"] == "调整教学参数"
    assert json.loads(first["before_json"]) == json.loads(second["after_json"]) == DEFAULTS
    assert json.loads(first["after_json"]) == json.loads(second["before_json"]) == request["values"]


def test_expired_and_changed_session(lab, clock):
    assert lab.client.get(URL).status_code == 200
    changed = lab.client.put(URL, json=change(coachSteps=1), headers={"X-MP-Learner": "member"})
    assert changed.status_code == 409 and changed.json()["code"] == "SESSION_CHANGED"
    clock.now += 60_000
    assert lab.client.get(URL).status_code == 401
    assert lab.client.put(URL, json=change(coachSteps=1)).status_code == 401
    assert not events(lab)


def test_roles_and_revocation_rechecked_after_discovery(lab, monkeypatch):
    probes = []

    def revoke(_service):
        probes.append(1)
        with lab.store.transaction(write=True) as db:
            db.execute("UPDATE accounts SET disabled=1 WHERE id='a'")
        return []

    monkeypatch.setattr(Deployment, "available", revoke)
    for role, status in [("guest", 401), ("member", 403)]:
        lab.use(role)
        assert lab.client.get(URL).status_code == status
        assert lab.client.put(URL, json=change(coachSteps=9)).status_code == status
    assert not probes
    lab.use("admin")
    assert lab.client.put(URL, json=change(coachSteps=9)).status_code == 403
    assert lab.client.get(URL).status_code == 403
    assert probes == [1] and not events(lab)
    with lab.store.transaction() as db:
        assert values(db) == DEFAULTS


@pytest.mark.parametrize(
    "invalid",
    [
        {"loginAttempts": 0},
        {"loginAttempts": 101},
        {"lockMinutes": 0},
        {"lockMinutes": 1441},
        {"coachSteps": 0},
        {"coachSteps": 13},
        {"coachSteps": 2.5},
        {"masteryThreshold": 0},
        {"masteryThreshold": 1.01},
        {"masteryThreshold": True},
        {"masteryThreshold": "0.7"},
        {"chunkSize": 0},
        {"chunkSize": 4001},
        {"chunkOverlap": -1},
        {"chunkOverlap": 800},
        {"chunkOverlap": 1.5},
        {"model": "unapproved"},
        {"model": "https://example.invalid/v1"},
        {"reason": "  \u200b  "},
        {"reason": "长" * 501},
        {"revision": True},
        {"extra": "data"},
    ],
)
def test_invalid_inputs_preserve_all_settings(lab, invalid):
    result = lab.client.put(URL, json=change(**invalid))
    assert result.status_code == 422
    assert result.json()["code"] == ("MODEL_UNAVAILABLE" if "model" in invalid else "INVALID_INPUT")
    assert lab.client.get(URL).json()["values"] == DEFAULTS
    assert not events(lab)


def test_no_partial_or_impersonated_update(lab):
    for data in ({"values": {"coachSteps": 3}}, {"actor": "manager"}, {"reason": None}):
        assert lab.client.put(URL, json=change() | data).status_code == 422
    assert not events(lab)


def test_one_winner_for_concurrent_edits(lab):
    with lab.store.transaction(write=True) as db:
        db.execute("UPDATE accounts SET is_admin=1 WHERE id='b'")
    ready = Barrier(2)

    def save(client, value):
        assert client.get(URL).json()["revision"] == 1
        ready.wait(timeout=5)
        return client.put(URL, json=change(lockMinutes=value))

    with TestClient(lab.client.app) as colleague, ThreadPoolExecutor(max_workers=2) as threads:
        lab.use("member")
        colleague.cookies.update(lab.client.cookies)
        lab.use("admin")
        results = list(threads.map(save, (lab.client, colleague), (1, 2)))
    success, conflict = sorted(results, key=lambda response: response.status_code)
    assert success.status_code == 200 and conflict.status_code == 409
    assert conflict.json()["code"] == "REVISION_CONFLICT"
    assert lab.client.get(URL).json() == success.json()
    [event] = events(lab)
    assert event["actor_id"] == ("a" if success.json()["values"]["lockMinutes"] == 1 else "b")


@pytest.mark.parametrize(
    ("operation", "table"), [("UPDATE", "system_settings"), ("INSERT", "audit_events")]
)
def test_write_failure_rolls_back_with_audit(lab, operation, table):
    baseline = lab.client.put(URL, json=change(coachSteps=2)).json()
    with lab.store.transaction(write=True) as db:
        db.execute(
            f"""CREATE TRIGGER reject_change BEFORE {operation} ON {table}
                BEGIN SELECT RAISE(ABORT,'synthetic failure'); END;"""
        )
    result = lab.client.put(URL, json=change(2, coachSteps=5))
    assert result.status_code == 503 and result.json()["code"] == "STORAGE_UNAVAILABLE"
    assert "synthetic" not in result.text
    assert lab.client.get(URL).json() == baseline
    assert len(events(lab)) == 1


def test_missing_settings_never_falls_back_after_upgrade(lab):
    with lab.store.transaction(write=True) as db:
        db.execute("DROP TABLE system_settings")
        with pytest.raises(sqlite3.OperationalError):
            values(db)
    assert lab.client.get(URL).status_code == 503
    assert lab.client.put(URL, json=change(coachSteps=8)).status_code == 503
    assert not events(lab)


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setenv("MP_LLM_BASE_URL", "http://127.0.0.1:18088/v1")
    monkeypatch.setenv("MP_LLM_MODEL", "model-a")
    monkeypatch.setenv("MP_LLM_MODELS", "model-a, model-b, offline")
    state = SimpleNamespace(ids=["model-b", "unknown", "model-a"], status=200, calls=0)

    def discover(_client, request, **kwargs):
        state.calls += 1
        assert "authorization" not in request.headers
        assert request.method == "GET" and str(request.url) == "http://127.0.0.1:18088/v1/models"
        return httpx.Response(
            state.status, json={"data": [{"id": name} for name in state.ids]}, request=request
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", discover)
    return state


def test_selection_requires_approval_and_fresh_service_status(lab, catalog, monkeypatch):
    original = lab.client.get(URL).json()
    assert original["models"] == ["model-a", "model-b"]
    assert original["defaults"]["model"] == original["values"]["model"] == "model-a"
    with lab.store.transaction() as db:
        started = chat(db)
    for model in ("unknown", "offline", None):
        result = lab.client.put(URL, json=change(model=model))
        assert result.status_code == 422 and result.json()["code"] == "MODEL_UNAVAILABLE"
    catalog.ids = ["model-a"]
    assert lab.client.put(URL, json=change(model="model-b")).status_code == 422
    assert not events(lab)
    catalog.ids.append("model-b")
    assert lab.client.put(URL, json=change(model="model-b")).json()["revision"] == 2
    with lab.store.transaction() as db:
        assert started.model == "model-a" and chat(db).model == "model-b"
    catalog.status = 503
    assert lab.client.put(URL, json=change(2, model="model-a")).status_code == 422
    edited = lab.client.put(URL, json=change(2, model="model-b", coachSteps=2)).json()
    assert edited["models"] == [] and edited["values"]["model"] == "model-b"
    monkeypatch.delenv("MP_LLM_MODELS")
    with lab.store.transaction() as db, pytest.raises(ProviderError, match="MODEL_UNAVAILABLE"):
        chat(db).complete([{"role": "user", "content": "禁止发出"}])
    catalog.status = 200
    assert lab.client.put(URL, json=change(3, model="model-a")).json()["revision"] == 4
    assert len(events(lab)) == 3


def test_no_probe_to_disabled_remote_or_invalid_endpoint(lab, catalog, monkeypatch):
    for url in ("https://example.invalid", "http://127.0.0.1:bad", "http://localhost/v1?param=1"):
        monkeypatch.setenv("MP_LLM_BASE_URL", url)
        result = lab.client.get(URL)
        assert result.json()["models"] == [] and result.json()["values"]["model"] is None
        assert url not in result.text
        assert lab.client.put(URL, json=change(model="model-a")).status_code == 422
    assert catalog.calls == 0 and not events(lab)


def test_removed_deployment_can_restore_without_offering_a_stale_model(lab, catalog, monkeypatch):
    assert lab.client.put(URL, json=change(model="model-b")).status_code == 200
    monkeypatch.delenv("MP_LLM_BASE_URL")
    removed = lab.client.get(URL).json()
    assert removed["models"] == [] and removed["defaults"]["model"] is None
    assert removed["values"]["model"] == "model-b"
    assert lab.client.put(URL, json=change(2, reason="恢复默认")).json()["values"] == DEFAULTS
    with lab.store.transaction() as db:
        assert chat(db).model == ""


def test_unresponsive_service_preserves_configuration_and_rejects_new_model(lab, catalog, monkeypatch):
    def timeout(_transport, request):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", timeout)
    snapshot = lab.client.get(URL).json()
    assert snapshot["models"] == []
    assert lab.client.put(URL, json=change(model="model-b", coachSteps=2)).status_code == 422
    assert lab.client.get(URL).json() == snapshot
    assert not events(lab)


def test_approved_remote_default_is_never_probed_by_the_settings_screen(lab, catalog, monkeypatch):
    monkeypatch.setenv("MP_LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("MP_REMOTE_ENABLED", "1")
    monkeypatch.setenv("MP_LLM_API_KEY", token_urlsafe(15))
    snapshot = lab.client.get(URL).json()
    assert snapshot["models"] == [] and snapshot["values"]["model"] == "model-a"
    assert lab.client.put(URL, json=change(model="model-b")).status_code == 422
    assert lab.client.put(URL, json=change(model="model-a", lockMinutes=2)).status_code == 200
    assert catalog.calls == 0 and len(events(lab)) == 1
