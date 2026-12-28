"""完整服务装配。参数修改与使用者走不同的真实登录会话。"""

from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from learning.library import create_engine
from learning.providers.embedding import LocalEncoder
from server.identity import accounts, passwords
from server.main import create_app
from tests.server.test_assessment import another, self_card, send
from tests.server.test_identity import call, login, register


@pytest.fixture
def system(tmp_path, clock, monkeypatch):
    monkeypatch.delenv("MP_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("MP_LLM_MODEL", raising=False)
    monkeypatch.delenv("MP_LLM_API_KEY", raising=False)

    def app():
        return create_app(
            tmp_path / "app.sqlite3", clock=clock, engine=create_engine(encoder=LocalEncoder())
        )

    with TestClient(app()) as manager, TestClient(app()) as learner:
        for client in (manager, learner):
            call(client, "/session", method="get")
        credentials = passwords.Registration(
            username="admin-settings", displayName="合成管理员", password=token_urlsafe(20)
        )
        encoded = passwords.encode(credentials.password)
        with manager.app.state.services.database.transaction(write=True) as db:
            accounts.create(db, credentials, encoded, clock.now, admin=True)
        assert login(manager, credentials.model_dump())["account"]["isAdmin"]
        yield manager, learner


def configure(manager, **changes):
    snapshot = call(manager, "/admin/settings", method="get")
    new = snapshot["values"] | changes if changes else snapshot["defaults"]
    result = call(
        manager,
        "/admin/settings",
        method="put",
        json={"revision": snapshot["revision"], "values": new, "reason": "核验生效时点"},
    )
    assert result["values"] == new and result["revision"] == snapshot["revision"] + 1


def test_login_policy_uses_first_failure_in_each_cycle(system, clock):
    manager, learner = system
    credentials, _ = register(learner, "student-settings")
    assert learner.get("/api/v1/admin/settings").status_code == 403
    call(learner, "/auth/logout")
    wrong = credentials | {"password": token_urlsafe(20)}
    login(learner, wrong, 401)
    configure(manager, loginAttempts=1, lockMinutes=1)
    for _ in range(3):
        login(learner, wrong, 401)
    login(learner, wrong, 423)
    clock.now += 15 * 60_000 - 1
    login(learner, credentials, 423)
    clock.now += 1
    login(learner, wrong, 423)
    clock.now += 60_000 - 1
    login(learner, credentials, 423)
    clock.now += 1
    assert login(learner, credentials)["account"]["username"] == credentials["username"]


def test_threshold_changes_only_on_next_graded_answer(system):
    manager, learner = system
    path = call(learner, "/paths", 201, json={"topic": "操作系统"})
    modules = [{"title": "进程管理", "points": [{"name": "进程调度", "type": "概念"}]}]
    saved = call(
        learner,
        f"/paths/{path['id']}",
        method="put",
        json={
            "topic": path["topic"],
            "goal": "",
            "libraryIds": [],
            "modules": modules,
            "revision": 1,
        },
    )
    card = self_card(
        learner, {"scope_id": path["id"], "point_id": saved["modules"][0]["points"][0]["id"]}
    )
    first = send(learner, card, "FCFS")
    assert first["mastery"] == 0.2 and not first["mastered"]
    second_card = another(learner, card)
    configure(manager, masteryThreshold=0.3)
    assert send(learner, card, "FCFS") == first
    second = send(learner, second_card, "FCFS")
    assert second["mastery"] == 0.4 and second["mastered"]
    configure(manager)
    assert send(learner, second_card, "FCFS") == second
    third = send(learner, another(learner, second_card), "FCFS")
    assert third["mastery"] == 0.6 and not third["mastered"]
    with learner.app.state.services.database.transaction() as db:
        assert [r[0] for r in db.execute("SELECT threshold FROM answers ORDER BY sequence")] == [
            0.8,
            0.3,
            0.8,
        ]


def test_new_index_uses_new_chunks_without_rewriting_archived_references(system):
    manager, learner = system
    lib = call(learner, "/libraries", 201, json={"name": "教学资料"})
    path = f"/libraries/{lib['id']}/documents"
    content = b"abcdefghijklmno"
    upload = {"file": ("lesson.txt", content, "text/plain")}

    def chunks(version):
        return call(learner, f"/versions/{version['versionId']}/chunks", method="get")["items"]

    original = call(learner, path, 201, files=upload)
    archived = chunks(original)
    assert [part["text"] for part in archived] == [content.decode()]
    configure(manager, chunkSize=6, chunkOverlap=2)
    updated = call(learner, path, 201, files=upload, data={"documentId": original["documentId"]})
    assert [part["text"] for part in chunks(updated)] == ["abcdef", "efghij", "ijklmn", "mno"]
    assert chunks(original) == archived
    configure(manager)
    assert chunks(original) == archived and len(chunks(updated)) == 4
