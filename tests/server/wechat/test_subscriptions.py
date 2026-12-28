"""真实 SQLite 作答、排期、授权和发送账本，微信边界使用离线替身。"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from server.context import timestamp
from server.review.schedule import DAY, MINUTE
from server.wechat.adapter import Configuration, ProviderFailure
from server.wechat.dispatch import dispatch, receipt

from .conftest import onboard, wxpost


def grant(wx):
    data = wxpost(wx.client, "subscription/challenge", {"code": wx.code()})
    assert data["templateId"] == wx.gateway.config.template_id
    return {"grantId": data["grantId"], "enabled": True, "result": "accept"}


def accept(wx):
    return wxpost(wx.client, "subscription", grant(wx))


def subscribe_status(wx):
    return wx.client.get("/api/v1/wechat/status").json()


def cancel(wx):
    return wxpost(wx.client, "subscription", {"enabled": False})


def issue(wx, count=1):
    client = wx.client
    path = client.post("/api/v1/paths", json={"topic": "操作系统"}).json()
    base = "/api/v1/paths/" + path["id"]
    points = [{"name": name, "type": "概念"} for name in ["进程调度", "页面置换"][:count]]
    updated = client.put(
        base,
        json={
            "topic": "操作系统",
            "goal": "",
            "revision": path["revision"],
            "libraryIds": [],
            "modules": [{"title": "目录", "points": points}],
        },
    )
    assert updated.status_code == 200
    first = None
    for point in updated.json()["modules"][0]["points"]:
        response = client.post(
            base + "/cards",
            json={
                "pointId": point["id"],
                "kind": "SHORT",
                "stem": "合成题目",
                "correctAnswer": "FCFS",
            },
        )
        assert response.status_code == 201
        submission = {"attemptId": response.json()["attemptId"], "answer": "RR"}
        saved = client.post("/api/v1/attempts/submit", json=submission)
        assert saved.status_code == 200
        if not first:
            first = (submission, saved.json())
    return first


def rows(wx):
    with wx.db.transaction() as db:
        return [dict(item) for item in db.execute("SELECT * FROM wechat_deliveries ORDER BY day")]


def due(wx):
    return wx.client.get("/api/v1/reviews").json()["items"]


def snapshot(wx):
    with wx.db.transaction() as db:
        return {
            table: [tuple(row) for row in db.execute("SELECT * FROM " + table)]
            for table in ("review_rounds", "progress", "attempts", "answers")
        }


def deliver(wx, send=True):
    return dispatch(wx.db, wx.gateway, wx.clock, send=send)["counts"]


def test_authorized_template_challenge_entitlement_and_revocation(wx):
    onboard(wx)
    assert (
        wxpost(wx.client, "subscription/challenge", {"code": wx.code("other")}, 409)["code"]
        == "BINDING_CONFLICT"
    )
    assert wxpost(wx.client, "subscription", {"enabled": True}, 422)["code"] == "CONFIRM_REQUIRED"
    data = grant(wx)
    other = wx.new()
    wxpost(other, "login", {"code": wx.code()})
    assert wxpost(other, "subscription", data, 403)["code"] == "ACCESS_DENIED"
    for _ in range(2):
        assert wxpost(wx.client, "subscription", data)["remaining"] == 1
    assert wxpost(wx.client, "subscription", {**data, "result": "reject"}, 409)["code"] == "GRANT_USED"
    pending = grant(wx)
    assert wxpost(other, "subscription", {"enabled": False})["remaining"] == 0
    assert wxpost(wx.client, "subscription", pending, 409)["code"] == "GRANT_CANCELLED"
    assert not wxpost(wx.client, "subscription", data)["subscribed"]
    assert not subscribe_status(wx)["subscribed"]


@pytest.mark.parametrize("decision", ["ban", "reject", "filter"])
def test_refusal_does_not_give_authorization(wx, decision):
    onboard(wx)
    answer = wxpost(wx.client, "subscription", {**grant(wx), "result": decision})
    assert not answer["subscribed"] and answer["remaining"] == 0


def test_deployment_change_does_not_reuse_another_template_or_lose_cancel(wx):
    onboard(wx)
    accept(wx)
    pending = grant(wx)
    previous = wx.gateway.config
    wx.gateway.config = Configuration(previous.app_id, previous.secret, "different")
    assert not subscribe_status(wx)["subscribed"]
    assert wxpost(wx.client, "subscription", pending, 409)["code"] == "TEMPLATE_CHANGED"
    wx.gateway.config = Configuration()
    assert not cancel(wx)["subscribed"]
    wx.gateway.config = previous
    assert subscribe_status(wx)["remaining"] == 0


def test_at_most_one_daily_send_concurrent_receipt_replay_and_current_list(wx):
    onboard(wx)
    accept(wx)
    assert accept(wx)["remaining"] == 2
    submission, first = issue(wx, 2)
    wx.clock.now += 9 * MINUTE
    assert not due(wx) and not deliver(wx)
    assert subscribe_status(wx)["remaining"] == 2
    wx.clock.now += MINUTE
    before = snapshot(wx)
    assert len(due(wx)) == 2
    assert deliver(wx, send=False) == {"READY": 1}
    assert not rows(wx) and not wx.gateway.deliveries
    with ThreadPoolExecutor(max_workers=4) as pool:
        result = list(pool.map(lambda _: deliver(wx), range(6)))
    assert result.count({"SENT": 1}) == 1 and result.count({"DUPLICATE": 1}) == 5
    assert wx.gateway.deliveries == [("subject-a", 2)]
    assert subscribe_status(wx)["remaining"] == 1
    saved = rows(wx)[0]
    assert saved["point_count"] == 2 and saved["status"] == "SENT"
    assert not receipt(wx.db, saved["id"], "ACCEPTED", wx.clock.now)
    assert not receipt(wx.db, saved["id"], "REJECTED", wx.clock.now)
    assert rows(wx)[0] == saved and snapshot(wx) == before
    assert wx.client.post("/api/v1/attempts/submit", json=submission).json() == first
    item = due(wx)[0]
    changed = wx.client.post(
        f"/api/v1/reviews/{item['roundId']}/reschedule",
        json={
            "dueAt": timestamp(wx.clock.now + 2 * DAY),
        },
    )
    assert changed.status_code == 200
    assert len(due(wx)) == 1
    wx.clock.now += DAY
    assert deliver(wx) == {"SENT": 1}
    assert wx.gateway.deliveries[-1] == ("subject-a", 1)
    assert subscribe_status(wx)["remaining"] == 0
    wx.clock.now += DAY
    assert deliver(wx) == {"UNAUTHORIZED": 1}
    assert len(wx.gateway.deliveries) == 2


def test_revocation_during_preparation_prevents_send_and_disabled_account_is_not_read(wx):
    first = onboard(wx)
    accept(wx)
    issue(wx)
    wx.clock.now += 10 * MINUTE
    before = snapshot(wx)
    wx.gateway.prepare_hook = lambda: cancel(wx)
    assert deliver(wx) == {"UNAUTHORIZED": 1}
    assert not wx.gateway.deliveries
    wx.gateway.prepare_hook = None
    accept(wx)
    with wx.db.transaction(write=True) as db:
        db.execute("UPDATE accounts SET disabled=1 WHERE id=?", (first["account"]["id"],))
    assert deliver(wx) == {"DISABLED": 1}
    assert not wx.gateway.deliveries and snapshot(wx) == before


def test_credential_failure_can_retry_before_network_send_only(wx):
    onboard(wx)
    accept(wx)
    issue(wx)
    wx.clock.now += 10 * MINUTE
    wx.gateway.ready = False
    before = snapshot(wx)
    assert deliver(wx) == {"PRECHECK_FAILED": 1}
    assert subscribe_status(wx)["remaining"] == 1
    assert not wx.gateway.deliveries
    wx.gateway.ready = True
    assert deliver(wx) == {"SENT": 1}
    assert len(wx.gateway.deliveries) == len(rows(wx)) == 1
    assert snapshot(wx) == before


@pytest.mark.parametrize(
    ("failure", "status"), [("UNAVAILABLE", "FAILED"), ("UNAUTHORIZED", "UNAUTHORIZED")]
)
def test_timeout_or_revocation_never_reorders_review_rounds(wx, failure, status):
    onboard(wx)
    accept(wx)
    accept(wx)
    issue(wx)
    wx.clock.now += 10 * MINUTE
    before = snapshot(wx)

    def fail():
        with wx.db.transaction(write=True) as db:
            assert db.execute("SELECT status FROM wechat_deliveries").fetchone()[0] == "IN_FLIGHT"
        raise ProviderFailure(failure)

    wx.gateway.send_hook = fail
    assert deliver(wx) == {status: 1}
    saved = rows(wx)[0]
    assert saved["status"] == status
    assert not receipt(wx.db, saved["id"], failure, wx.clock.now)
    assert deliver(wx) == {"DUPLICATE": 1}
    assert len(wx.gateway.deliveries) == 1 and snapshot(wx) == before and len(due(wx)) == 1
    assert subscribe_status(wx)["remaining"] == (0 if status == "UNAUTHORIZED" else 1)


def test_cross_device_feedback_never_rescores_or_crosses_learner(wx):
    first = onboard(wx)
    submission, saved = issue(wx)
    second = wx.new()
    who = wxpost(second, "login", {"code": wx.code()})
    assert who["learnerId"] == first["learnerId"]
    before = snapshot(wx)
    assert second.post("/api/v1/attempts/submit", json=submission).json() == saved
    conflict = second.post("/api/v1/attempts/submit", json={**submission, "answer": "FCFS"})
    assert conflict.status_code == 409 and conflict.json()["code"] == "ATTEMPT_CONFLICT"
    other = wx.new()
    assert other.post("/api/v1/attempts/submit", json=submission).status_code == 403
    assert snapshot(wx) == before
