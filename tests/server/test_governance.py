"""教师审核、状态通知、禁用与锁定的互相独立及授权变更审计。"""

import json
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from server.context import timestamp
from server.main import create_app
from tools.make_handouts import make_pdf

from .test_courses import create
from .test_identity import API, call, credentials, login, register


@pytest.fixture
def factory(storage, clock):
    # 和部署命令使用同一套正式迁移，接受服务端测试时钟。
    return lambda: create_app(storage, clock=clock)


@pytest.fixture
def admin(client, factory, storage):
    data = credentials("admin-test")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "server.identity.admin",
            "create",
            "--database",
            str(storage),
            "--username",
            data["username"],
            "--display-name",
            "管理员",
            "--password-stdin",
        ],
        check=False,
        input=data["password"] + "\n",
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert result.returncode == 0
    assert data["password"] not in result.stderr + result.stdout
    with TestClient(factory()) as c:
        assert login(c, data)["account"]["isAdmin"]
        yield c


def apply(c, expected=201, filename="申请.pdf", content=None):
    return call(
        c,
        "/teacher-applications",
        expected,
        data={"statement": "内部测试材料"},
        files={"proof": (filename, make_pdf(1, "test-only") if content is None else content)},
    )


def decide(c, application, decision="APPROVED", reason="", expected=200):
    return call(
        c,
        f"/admin/teacher-applications/{application['id']}/decision",
        expected,
        json={"decision": decision, "reason": reason},
    )


def toggle(c, target, disabled, expected=200):
    return call(
        c,
        "/admin/accounts/" + target + "/status",
        expected,
        json={"disabled": disabled, "reason": "核验处理"},
    )


def test_approval_rejection_proof_isolation_and_notifications(client, admin, factory, clock):
    register(client)
    assert apply(client, 422, content=b"not a PDF")["code"] == "INVALID_PROOF"
    assert apply(client, 422, content=b"")["code"] == "INVALID_PROOF"
    assert apply(client, 413, content=b"x" * (5 * 1024 * 1024 + 1))["code"] == "PROOF_TOO_LARGE"
    assert not client.get(API + "/auth/me").json()["application"]
    app = apply(client)
    assert app["status"] == "PENDING"
    assert apply(client, 409)["code"] == "APPLICATION_PENDING"
    assert client.get(API + "/admin/teacher-applications").status_code == 403
    assert client.post(API + "/courses", json={"name": "系统", "term": "秋"}).status_code == 403
    old = f"/teacher-applications/{app['id']}/proof"
    with TestClient(factory()) as other:
        register(other, "observer")
        assert other.get(API + old).status_code == 403
        assert decide(other, app, expected=403)["code"] == "ACCESS_DENIED"
        assert admin.get(API + old).content == client.get(API + old).content == make_pdf(1, "test-only")
        assert admin.get(API + "/admin/teacher-applications?status=PENDING").json() == {"items": [app]}
        assert decide(admin, app, "REJECTED", "", 422)["code"] == "REASON_REQUIRED"
        denied = decide(admin, app, "REJECTED", "材料需补正")
        assert denied["reason"] == "材料需补正" and denied["status"] == "REJECTED"
        assert client.get(API + "/auth/me").json()["application"] == denied
        assert decide(admin, app, expected=409)["code"] == "ALREADY_REVIEWED"
        [notice] = client.get(API + "/notifications").json()["items"]
        assert notice["message"] == denied["reason"] and notice["readAt"] is None
        route = f"/notifications/{notice['id']}/read"
        assert other.post(API + route).status_code == 403
        read = call(client, route)
        clock.now += 1
        assert call(client, route) == read
        buf = BytesIO()
        Image.new("RGB", (50, 36), "white").save(buf, format="PNG")
        fresh = apply(client, filename="说明.png", content=buf.getvalue())
        assert fresh["id"] != app["id"]
        assert decide(admin, fresh)["status"] == "APPROVED"
        assert client.get(API + "/auth/me").json()["qualification"] == "APPROVED"
        assert apply(client, 409)["code"] == "ALREADY_QUALIFIED"
        assert create(client)["role"] == "TEACHER"
        audit = admin.get(API + "/admin/audit").json()
        assert "内部测试材料" not in json.dumps(audit, ensure_ascii=False)
        assert len([row for row in audit["items"] if row["action"] == "TEACHER_REVIEWED"]) == 2


@pytest.mark.parametrize("table,mode", [("notifications", "ABORT"), ("audit_events", "IGNORE")])
def test_audit_or_notification_failure_leaves_pending(client, admin, table, mode):
    register(client)
    app = apply(client)
    store = client.app.state.services.database
    with store.transaction(write=True) as db:
        fault = "RAISE(IGNORE)" if mode == "IGNORE" else "RAISE(ABORT,'failure')"
        db.execute(f"CREATE TRIGGER failure BEFORE INSERT ON {table} BEGIN SELECT {fault}; END")
    assert decide(admin, app, expected=503)["code"] == "STORAGE_UNAVAILABLE"
    assert client.get(API + "/auth/me").json()["qualification"] == "PENDING"
    assert client.get(API + "/notifications").json() == {"items": []}
    with store.transaction(write=True) as db:
        assert db.execute("SELECT status FROM teacher_applications").fetchone()[0] == "PENDING"
        db.execute("DROP TRIGGER failure")
    barrier = Barrier(4)

    def submit(_):
        barrier.wait(timeout=10)
        return admin.post(
            f"{API}/admin/teacher-applications/{app['id']}/decision", json={"decision": "APPROVED"}
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(submit, range(4))) == [200, 409, 409, 409]
    assert len(client.get(API + "/notifications").json()["items"]) == 1


def test_disable_restore_reset_lock_overlap_and_current_session(client, admin, factory, clock):
    data, who = register(client)
    uid = who["account"]["id"]
    decide(admin, apply(client))
    base = "/admin/accounts/" + uid
    assert client.get(API + "/admin/audit").status_code == 403
    assert client.get(API + "/admin/accounts").status_code == 403
    assert admin.post(API + base + "/status", json={"disabled": True, "reason": " "}).status_code == 422
    assert (
        toggle(admin, admin.get(API + "/auth/me").json()["account"]["id"], True, 403)["code"]
        == "ACCESS_DENIED"
    )
    with TestClient(factory()) as other:
        for i in range(5):
            login(other, data | {"password": "bad"}, 401 if i < 4 else 423)
        assert client.get(API + "/courses").status_code == 200
        locked = toggle(admin, uid, True)
        assert locked["qualification"] == "APPROVED" and locked["lockedUntil"] == timestamp(
            clock.now + 900000
        )
        assert client.get(API + "/reviews").json()["code"] == "ACCOUNT_DISABLED"
        new_password = secrets.token_urlsafe(18)
        reset = call(
            admin, base + "/reset-password", json={"password": new_password, "reason": "重置申请"}
        )
        assert reset["disabled"] and reset["lockedUntil"] == locked["lockedUntil"]
        new = data | {"password": new_password}
        assert login(other, new, 403)["code"] == "ACCOUNT_DISABLED"
        assert toggle(admin, uid, False)["lockedUntil"] == locked["lockedUntil"]
        assert client.get(API + "/reviews").status_code == 401
        assert login(other, new, 423)["code"] == "ACCOUNT_LOCKED"
        toggle(admin, uid, True)
        clock.now += 16 * 60000
        assert login(other, new, 403)["code"] == "ACCOUNT_DISABLED"
        active = toggle(admin, uid, False)
        assert active["lockedUntil"] is None and active["qualification"] == "APPROVED"
        assert login(other, data, 401)["code"] == "INVALID_CREDENTIALS"
        assert login(other, new)["qualification"] == "APPROVED"
        assert not client.get(API + "/auth/me").is_success
    [hit] = admin.get(API + "/admin/accounts", params={"q": "FIRST"}).json()["items"]
    assert hit == active
    older = clock.now - 16 * 60000
    params = {"start": timestamp(older), "end": timestamp(clock.now), "action": "ACCOUNT_STATUS"}
    rows = admin.get(API + "/admin/audit", params=params).json()["items"]
    assert len(rows) == 3 and all(r["target"] == uid for r in rows)
    assert rows[0]["before"] == {"disabled": False} and rows[0]["after"] == {"disabled": True}
    assert new_password not in admin.get(API + "/admin/audit").text
    clock.now += 91 * 86400000
    with admin.app.state.services.database.transaction() as db:
        assert (
            db.execute("SELECT count(*) FROM audit_events WHERE action='ACCOUNT_STATUS'").fetchone()[0]
            == 4
        )


def test_course_library_cannot_become_private_and_revoked_assistant_loses_original(
    client, admin, factory, monkeypatch
):
    from .test_courses import grant

    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.delenv("MP_EMBED_BASE_URL", raising=False)
    register(client, "instructor")
    decide(admin, apply(client))
    course = create(client)
    url = f"/courses/{course['id']}"
    scope = course["id"]
    library = call(client, url + "/libraries", 201, json={"name": "班内参考"})
    lib = library["id"]
    assert library["canManage"] and library["courseId"] == scope
    assert client.get(API + "/libraries").json()["items"] == []
    assert client.post(API + "/paths", json={"topic": "私人", "libraryIds": [lib]}).status_code == 403
    assert client.get(API + "/paths").json()["items"] == []
    document = call(
        client,
        f"/libraries/{lib}/documents",
        201,
        files={"file": ("notes.txt", b"The scheduler selects a ready task.", "text/plain")},
    )
    assert document["status"] == "READY"
    version = f"/versions/{document['versionId']}"
    with TestClient(factory()) as assistant:
        register(assistant, "helper")
        assert assistant.get(API + version + "/original").status_code == 403
        grant(client, course, "helper")
        assert assistant.get(API + f"/libraries/{lib}").json() == library | {"canManage": False}
        assert assistant.get(API + version + "/original").content.startswith(b"The scheduler")
        assert assistant.delete(API + f"/libraries/{lib}").status_code == 403
        assert assistant.post(API + f"/documents/{document['documentId']}/archive").status_code == 403
        assert assistant.post(API + url + "/libraries", json={"name": "禁止"}).status_code == 403
        assert (
            assistant.post(API + f"/paths/{scope}/search", json={"query": "scheduler"}).status_code
            == 403
        )
        assert (
            call(assistant, url + "/search", json={"query": "scheduler"})["hits"][0]["versionId"]
            == document["versionId"]
        )
        grant(client, course, "helper", False)
        for endpoint in (
            version + "/original",
            version + "/chunks",
            f"/libraries/{lib}",
            url + "/libraries",
        ):
            assert assistant.get(API + endpoint).status_code == 403
        assert assistant.post(API + url + "/search", json={"query": "scheduler"}).status_code == 403
        assert admin.get(API + version + "/original").status_code == 403
    assert client.delete(API + f"/libraries/{lib}").status_code == 204
    assert client.get(API + url + "/libraries").json()["items"] == []
    with client.app.state.services.database.transaction() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
