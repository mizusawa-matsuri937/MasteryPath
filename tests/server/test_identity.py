"""UC-12A 密码与会话。测试账号仅存在于临时库，密码由测试进程临时产生。"""

import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from server.context import COOKIE_NAME
from server.identity import passwords

API = "/api/v1"


def credentials(username):
    return {"username": username, "displayName": username, "password": " " + secrets.token_hex(9) + " "}


def call(client, path, expected=200, method="post", **kwargs):
    res = client.request(method, API + path, **kwargs)
    assert res.status_code == expected, (path, res.text[:160])
    return res.json() if res.content else None


def register(client, username="first"):
    data = credentials(username)
    return data, call(client, "/auth/register", 201, json=data)


def login(client, data, status=200):
    return call(client, "/auth/login", status, json={k: data[k] for k in ("username", "password")})


def test_claim_requires_original_session_and_explicit_confirmation(client, study, factory):
    guest = study["learner_id"]
    old = dict(client.cookies)
    data, who = register(client)
    assert who["qualification"] == "NONE" and not who["account"]["isAdmin"]
    assert who["learnerId"] != guest and who["canClaim"] and not who["claimConflict"]
    assert client.get(API + "/paths").json()["items"] == []
    assert call(client, "/auth/claim", 422, json={"confirm": False})["code"] == "CONFIRM_REQUIRED"
    assert (
        call(client, "/auth/claim", 422, json={"confirm": True, "learnerId": guest})["code"]
        == "INVALID_INPUT"
    )
    with TestClient(factory()) as other:
        other.cookies.update(old)
        assert other.get(API + "/paths").status_code == 401
        parallel = login(other, data)
        assert not parallel["canClaim"]
        assert other.post(API + "/auth/claim", json={"confirm": True}).status_code == 409
        claimed = call(client, "/auth/claim", json={"confirm": True})
        assert claimed["learnerId"] == guest and not claimed["canClaim"]
        assert other.get(API + "/paths").status_code == 401
        assert login(other, data)["learnerId"] == guest
        assert other.get(API + "/paths").json()["items"][0]["id"] == study["scope_id"]
    assert call(client, "/auth/logout")["account"] is None
    assert client.get(f"{API}/paths/{study['scope_id']}").status_code == 403
    assert login(client, data)["learnerId"] == guest


def test_both_sides_populated_and_stale_ui_request_are_isolated(client, study):
    guest = study["learner_id"]
    data, who = register(client)
    call(client, "/paths", 201, json={"topic": "账号独立路径"})
    stale = call(client, "/paths", 409, json={"topic": "错投"}, headers={"X-MP-Learner": guest})
    assert stale["code"] == "SESSION_CHANGED"
    assert call(client, "/auth/claim", 409, json={"confirm": True})["code"] == "CLAIM_CONFLICT"
    assert call(client, "/auth/logout")["learnerId"] == guest
    assert client.get(API + "/paths").json()["items"][0]["id"] == study["scope_id"]
    both = login(client, data)
    assert both["claimConflict"] and not both["canClaim"] and both["learnerId"] == who["learnerId"]
    assert [p["topic"] for p in client.get(API + "/paths").json()["items"]] == ["账号独立路径"]
    assert client.get(f"{API}/paths/{study['scope_id']}").status_code == 403


def test_invalid_credentials_hashes_whitespace_and_lock_boundary(client, clock):
    data = credentials("测试A")
    assert client.post(API + "/auth/register", json=data | {"isAdmin": True}).status_code == 422
    assert client.post(API + "/auth/register", json=data | {"password": "  " * 5}).status_code == 422
    first = call(client, "/auth/register", 201, json=data)
    assert client.post(API + "/auth/register", json=data | {"username": "测试a"}).status_code == 409
    assert first["account"] == {
        "id": first["account"]["id"],
        "username": "测试A",
        "displayName": "测试A",
        "isAdmin": False,
    }
    call(client, "/auth/logout")
    call(client, "/auth/register", 201, json=data | {"username": "账号B"})
    with client.app.state.services.database.transaction() as db:
        values = [r[0] for r in db.execute("SELECT password_digest FROM accounts")]
        assert len(set(values)) == 2 and all(data["password"] not in v for v in values)
        assert all(passwords.verify(data["password"], v) for v in values)
        assert data["password"] not in str([tuple(r) for r in db.execute("SELECT * FROM audit_events")])
    call(client, "/auth/logout")
    assert (
        login(client, data | {"password": data["password"].strip()}, 401)["code"]
        == "INVALID_CREDENTIALS"
    )
    assert login(client, data)["account"] == first["account"]
    call(client, "/auth/logout")
    for i in range(5):
        assert login(client, data | {"password": "bad"}, 401 if i < 4 else 423)["code"] == (
            "INVALID_CREDENTIALS" if i < 4 else "ACCOUNT_LOCKED"
        )
    clock.now += 899999
    assert login(client, data, 423)["code"] == "ACCOUNT_LOCKED"
    clock.now += 1
    assert login(client, data)["account"] == first["account"]
    with client.app.state.services.database.transaction() as db:
        assert tuple(
            db.execute(
                "SELECT failures,failure_limit,locked_until FROM accounts WHERE username=?",
                (data["username"],),
            ).fetchone()
        ) == (0, None, None)


def test_claim_is_atomic_and_rejects_expired_guest(client, clock, study):
    _, who = register(client)
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER claim_fault AFTER INSERT ON audit_events
            WHEN NEW.action='SPACE_CLAIMED' BEGIN SELECT RAISE(ABORT,'forced'); END""")
    assert call(client, "/auth/claim", 503, json={"confirm": True})["code"] == "STORAGE_UNAVAILABLE"
    assert client.get(API + "/auth/me").json() == who
    with store.transaction(write=True) as db:
        db.execute("DROP TRIGGER claim_fault")
        db.execute("UPDATE account_sessions SET guest_expires_at=?", (clock.now,))
    assert not client.get(API + "/auth/me").json()["canClaim"]
    assert call(client, "/auth/claim", 409, json={"confirm": True})["code"] == "CLAIM_UNAVAILABLE"


def test_parallel_register_same_name_has_one_account(client):
    store = client.app.state.services.database
    start = Barrier(2)
    data = credentials("same-user")

    def new(_):
        start.wait(timeout=10)
        return client.post(API + "/auth/register", json=data).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(new, range(2))) == [201, 409]
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM account_sessions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1


def test_authentication_cookie_rotation_and_disabled_session(client, clock):
    guest = client.cookies[COOKIE_NAME]
    _, who = register(client)
    assert client.cookies[COOKIE_NAME] != guest
    with client.app.state.services.database.transaction(write=True) as db:
        db.execute("UPDATE accounts SET disabled=1 WHERE id=?", (who["account"]["id"],))
    for url in ("/paths", "/session", "/auth/me", "/reviews", "/libraries"):
        assert client.get(API + url).json()["code"] == "ACCOUNT_DISABLED"
    out = call(client, "/auth/logout", headers={"X-MP-Learner": who["learnerId"]})
    assert out["account"] is None
    assert client.get(API + "/paths").json() == {"items": []}


def test_revoked_account_cookie_cannot_transfer_guest_via_login_or_logout(client, study, factory, clock):
    # 另一份仍有效的原访客凭据只能从原会话取得，这里由测试库模拟。
    from server.identity.sessions import new_guest

    guest = study["learner_id"]
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        original, _, _ = new_guest(db, clock.now, (guest, clock.now + 3600000))
    first, who = register(client)
    revoked = dict(client.cookies)
    assert who["canClaim"]
    with store.transaction(write=True) as db:
        db.execute(
            "UPDATE account_sessions SET revoked_at=? WHERE account_id=?",
            (clock.now, who["account"]["id"]),
        )
    assert client.get(API + "/auth/me").status_code == 401
    new, other = register(client, "new-user")
    assert not other["canClaim"] and other["learnerId"] != guest
    with TestClient(factory()) as retry:
        retry.cookies.update(revoked)
        assert call(retry, "/auth/logout")["learnerId"] != guest
        assert not login(retry, new)["canClaim"]
        retry.cookies.clear()
        retry.cookies[COOKIE_NAME] = original
        assert retry.get(API + "/session").json() == {"learnerId": guest}
        assert login(retry, first)["canClaim"]
        claimed = call(retry, "/auth/claim", json={"confirm": True})
        assert claimed["learnerId"] == guest
    assert client.get(API + "/paths").json() == {"items": []}


def test_two_guests_cannot_lose_pending_origin_on_competing_sign_in(client, study, factory):
    data, first = register(client)
    assert first["canClaim"]
    with TestClient(factory()) as second:
        guest = second.get(API + "/session").json()["learnerId"]
        local = call(second, "/paths", 201, json={"topic": "另一份访客路径"})
        cookie = second.cookies[COOKIE_NAME]
        assert login(second, data, 409)["code"] == "CLAIM_PENDING"
        assert second.cookies[COOKIE_NAME] == cookie
        assert call(client, "/auth/claim", json={"confirm": True})["learnerId"] == study["learner_id"]
        assert second.get(API + "/session").json()["learnerId"] == guest
        assert second.get(API + "/paths").json()["items"][0]["id"] == local["id"]
        assert login(second, data)["claimConflict"]
        assert call(second, "/auth/logout")["learnerId"] == guest
