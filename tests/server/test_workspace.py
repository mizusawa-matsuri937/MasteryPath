import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from server.context import COOKIE_NAME
from server.db import ROOT

API = "/api/v1"
SAMPLE = json.loads((ROOT / "fixtures/m1.json").read_text())["http"]


def make_path(c):
    result = c.post(API + "/paths", json=SAMPLE["create"]["request"])
    assert result.status_code == 201
    return result.json()


def library(c):
    result = c.post(API + "/libraries", json={"name": "我的讲义"})
    assert result.status_code == 201
    return result.json()["id"]


def update(draft):
    return {k: deepcopy(draft[k]) for k in ["topic", "goal", "revision", "modules", "libraryIds"]}


def test_create_empty_then_reorder_move_and_read_after_restart(factory):
    with TestClient(factory()) as c:
        c.get(API + "/session")
        assert c.get(API + "/paths").json() == SAMPLE["empty"]["body"]
        blank = c.post(API + "/paths", json={"topic": " \n "})
        assert blank.status_code == 422 and blank.json() == SAMPLE["blank"]["body"]
        draft = make_path(c)
        assert draft["status"] == "DRAFT" and draft["revision"] == 1 and not draft["modules"]
        path = API + "/paths/" + draft["id"]
        body = update(draft)
        body["modules"] = [
            {
                "title": "进程管理",
                "points": [
                    {"name": "进程调度", "type": "概念"},
                    {"name": "时钟中断", "type": "流程"},
                ],
            },
            {"title": "存储管理", "points": []},
        ]
        body["libraryIds"] = [library(c), library(c)]
        original = c.put(path, json=body).json()
        assert original["status"] == "ACTIVE" and original["revision"] == 2
        reversed_map = update(original)
        reversed_map["modules"].reverse()
        reversed_map["modules"][1]["points"].reverse()
        reversed_map["libraryIds"].reverse()
        reversed_map["modules"][1]["points"][1]["name"] = "调度器"
        reordered = c.put(path, json=reversed_map).json()
        assert reordered["modules"] == reversed_map["modules"]
        assert reordered["libraryIds"] == body["libraryIds"][::-1]
        moved = update(reordered)
        moved["modules"][0]["points"] = moved["modules"].pop()["points"]
        stored = c.put(path, json=moved).json()
        assert stored["modules"] == moved["modules"]
        assert stored["createdAt"] == draft["createdAt"]
        cookies = dict(c.cookies)
    with TestClient(factory()) as user:
        user.cookies.update(cookies)
        assert user.get(path).json() == stored
        assert user.get(API + "/paths").json() == {"items": [stored]}
        with user.app.state.services.database.transaction() as db:
            snapshots = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT snapshot FROM path_revisions WHERE path_id=? ORDER BY revision",
                    (draft["id"],),
                )
            ]
            assert snapshots == [draft, original, reordered, stored]


def test_ownership_is_not_caller_specified(client, factory):
    victim = make_path(client)
    lib = library(client)
    path = API + "/paths/" + victim["id"]
    owner = client.get(API + "/session").json()["learnerId"]
    with TestClient(factory()) as other:
        assert other.get(path).status_code == 401
        other.cookies.set(COOKIE_NAME, owner)
        assert other.get(path).status_code == 401
        other.cookies.clear()
        assert other.get(API + "/session").json()["learnerId"] != owner
        other.headers["X-Learner-Id"] = owner
        assert other.get(API + "/paths", params={"learnerId": owner}).json()["items"] == []
        assert other.get(API + "/libraries").json()["items"] == []
        assert other.get(path).json() == SAMPLE["forbidden"]["body"]
        assert other.put(path, json=update(victim)).status_code == 403
        assert other.delete(API + "/libraries/" + lib).status_code == 403
        forged = {"learnerId": owner, "topic": "个人"}
        assert other.post(API + "/paths", json=forged).status_code == 422
        assert other.post(API + "/paths", json={"topic": "个人", "libraryIds": [lib]}).status_code == 403
        assert other.get(API + "/paths").json()["items"] == []
    assert client.get(path).json() == victim


@pytest.mark.parametrize(
    "bad,expected",
    [
        ({"modules": [{"title": " "}]}, 422),
        ({"modules": [{"id": "unknown", "title": "伪造模块"}]}, 403),
        (
            {"modules": [{"title": "章", "points": [{"id": "unknown", "name": "点", "type": "概念"}]}]},
            403,
        ),
        ({"modules": [{"title": "章", "points": [{"name": "点", "type": "未知"}]}]}, 422),
        (
            {
                "modules": [
                    {"title": "章", "points": [{"name": "点", "type": "概念", "active": "false"}]}
                ]
            },
            422,
        ),
        ({"libraryIds": ["invalid"]}, 403),
        ({"revision": 0}, 422),
        ({"topic": "a" * 121}, 422),
        ({"ownerId": "someone"}, 422),
        ({"goal": "abc\x00"}, 422),
    ],
)
def test_bad_update_keeps_original(client, bad, expected):
    draft = make_path(client)
    url = API + "/paths/" + draft["id"]
    assert client.put(url, json=update(draft) | bad).status_code == expected
    assert client.get(url).json() == draft


def test_concurrent_edit_one_winner_and_conflict_never_overwrites(client):
    path = make_path(client)
    url = API + "/paths/" + path["id"]
    lock = Barrier(8)

    def submit(index):
        data = update(path) | {"topic": f"主题{index}"}
        lock.wait(timeout=5)
        return client.put(url, json=data)

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(submit, range(8)))
    assert sorted(r.status_code for r in responses) == [200] + [409] * 7
    assert all(r.json() == SAMPLE["conflict"]["body"] for r in responses if r.status_code == 409)
    assert client.get(url).json() == next(r.json() for r in responses if r.status_code == 200)


def test_library_link_protection_unlink_and_stale_lookup(client):
    lib = library(client)
    draft = make_path(client)
    path = API + "/paths/" + draft["id"]
    url = API + "/libraries/" + lib
    assert client.put(path, json=update(draft) | {"libraryIds": [lib, lib]}).status_code == 422
    linked = client.put(path, json=update(draft) | {"libraryIds": [lib]}).json()
    rejected = client.delete(url)
    assert rejected.status_code == 409 and rejected.json() == SAMPLE["inUse"]["body"]
    unlinked = client.put(path, json=update(linked) | {"libraryIds": []}).json()
    assert client.delete(url).status_code == 204
    assert client.put(path, json=update(unlinked) | {"libraryIds": [lib]}).status_code == 403
    assert client.get(path).json() == unlinked


def test_deactivation_hook_shares_transaction_and_rolls_back(factory):
    fail = True

    def remove_schedule(db, scope, point, now):
        db.execute("INSERT INTO cancelled VALUES (?, ?, ?)", (scope, point, now))
        if fail:
            raise sqlite3.OperationalError("deliberate synthetic failure")

    with TestClient(factory(on_deactivate=remove_schedule)) as c:
        c.get(API + "/session")
        with c.app.state.services.database.transaction(write=True) as db:
            db.execute("CREATE TABLE cancelled (scope, point, at)")
        draft = make_path(c)
        path = API + "/paths/" + draft["id"]
        first = update(draft) | {
            "modules": [{"title": "章", "points": [{"name": "点", "type": "概念"}]}]
        }
        saved = c.put(path, json=first).json()
        assert c.put(path, json=update(saved) | {"modules": []}).status_code == 422
        duplicate = update(saved)
        duplicate["modules"] *= 2
        assert c.put(path, json=duplicate).status_code == 422
        inactive = update(saved)
        inactive["modules"][0]["points"][0]["active"] = False
        inactive["libraryIds"] = [library(c)]
        assert c.put(path, json=inactive).status_code == 503
        assert c.get(path).json() == saved
        with c.app.state.services.database.transaction() as db:
            assert db.execute("SELECT count(*) FROM cancelled").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM path_revisions").fetchone()[0] == 2
        fail = False
        final = c.put(path, json=inactive).json()
        assert final["status"] == "DRAFT" and final["modules"] == inactive["modules"]
        assert c.put(path, json=update(final)).status_code == 200
        with c.app.state.services.database.transaction() as db:
            assert db.execute("SELECT count(*) FROM cancelled").fetchone()[0] == 1


@pytest.mark.parametrize("blank", ["\u200b", "\u2067\u2069", "\ufeff \u200e\u3000"])
def test_invisible_names_are_not_topics_or_labels(client, blank):
    invalid = client.post(API + "/paths", json={"topic": blank})
    assert invalid.status_code == 422 and invalid.json()["code"] == "EMPTY_TOPIC"
    assert client.post(API + "/libraries", json={"name": blank}).status_code == 422
    valid = client.post(API + "/paths", json={"topic": "章\u200b节"})
    assert valid.status_code == 201 and valid.json()["topic"] == "章\u200b节"
    draft = valid.json()
    body = update(draft) | {"modules": [{"title": blank}]}
    assert client.put(API + "/paths/" + draft["id"], json=body).status_code == 422
