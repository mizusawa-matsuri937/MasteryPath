"""Fault-injection tests for writes ignored without a database exception."""

import sqlite3
from contextlib import contextmanager

import pytest

from server.review.schedule import MINUTE
from server.wechat.dispatch import main
from tests.server.test_identity import register

from .conftest import current, onboard, start, wxpost
from .test_qr import approve, challenge
from .test_subscriptions import accept, cancel, deliver, grant, issue, rows, snapshot, subscribe_status


@contextmanager
def ignore(wx, operation):
    with wx.db.transaction(write=True) as db:
        db.execute(f"CREATE TRIGGER skip_write BEFORE {operation} BEGIN SELECT RAISE(IGNORE); END")
    try:
        yield
    finally:
        with wx.db.transaction(write=True) as db:
            db.execute("DROP TRIGGER skip_write")


def unavailable(client, path, body):
    assert wxpost(client, path, body, 503)["code"] == "STORAGE_UNAVAILABLE"


def test_cannot_exchange_until_single_use_code_is_recorded(wx):
    code = wx.code()
    with ignore(wx, "INSERT ON wechat_spent_codes"):
        unavailable(wx.client, "login", {"code": code})
        assert code in wx.gateway.codes
    assert wxpost(wx.client, "login", {"code": code})["status"] == "CONFIRM_REQUIRED"


@pytest.mark.parametrize("operation", ["INSERT ON wechat_bindings", "DELETE ON wechat_challenges"])
def test_account_link_and_confirmation_are_indivisible(wx, operation):
    body = {"ticket": start(wx)["ticket"], "displayName": "合成同学", "confirm": True}
    with ignore(wx, operation):
        unavailable(wx.client, "confirm", body)
        assert current(wx.client)["account"] is None
        with wx.db.transaction() as db:
            assert not db.execute("SELECT 1 FROM accounts").fetchone()
            assert not db.execute("SELECT 1 FROM wechat_bindings").fetchone()
    assert wxpost(wx.client, "confirm", body)["account"]


def test_challenge_replacement_approval_and_consumption_must_persist(wx):
    onboard(wx)
    browser = wx.new()
    qr = challenge(browser)
    with ignore(wx, "UPDATE OF status ON wechat_challenges"):
        unavailable(browser, "qr", {"purpose": "LOGIN"})
        unavailable(browser, "qr/cancel", qr)
        assert approve(wx, qr, 503)["code"] == "STORAGE_UNAVAILABLE"
        assert wxpost(browser, "qr/poll", qr)["status"] == "PENDING"
    approve(wx, qr)
    with ignore(wx, "UPDATE OF status ON wechat_challenges"):
        unavailable(browser, "qr/poll", qr)
        assert current(browser)["account"] is None
    assert wxpost(browser, "qr/poll", qr)["status"] == "APPROVED"


def test_pairing_errors_must_be_saved_before_acknowledgement(wx):
    browser = wx.new()
    register(browser)
    qr = challenge(browser, "BIND")
    pairing = approve(wx, qr)["pairingCode"]
    wrong = {**qr, "pairingCode": "000000" if pairing != "000000" else "111111"}
    with ignore(wx, "UPDATE OF pairing_errors ON wechat_challenges"):
        unavailable(browser, "qr/poll", wrong)
    for _ in range(4):
        assert wxpost(browser, "qr/poll", wrong, 422)["code"] == "PAIRING_MISMATCH"
    with ignore(wx, "UPDATE OF pairing_errors ON wechat_challenges"):
        unavailable(browser, "qr/poll", wrong)
    assert wxpost(browser, "qr/poll", wrong, 409)["code"] == "QR_CANCELLED"


@pytest.mark.parametrize(
    "operation",
    [
        "UPDATE OF status ON wechat_challenges",
        "INSERT ON wechat_subscriptions",
    ],
)
def test_lost_consent_write_keeps_quota_unchanged_and_retry_usable_once(wx, operation):
    onboard(wx)
    data = grant(wx)
    with ignore(wx, operation):
        for _ in range(2):
            unavailable(wx.client, "subscription", data)
        assert subscribe_status(wx)["remaining"] == 0
    for _ in range(2):
        assert wxpost(wx.client, "subscription", data)["remaining"] == 1


@pytest.mark.parametrize(
    "operation",
    [
        "UPDATE OF status ON wechat_challenges",
        "UPDATE OF remaining ON wechat_subscriptions",
    ],
)
def test_revocation_rolls_back_all_or_invalidates_pending_grants(wx, operation):
    onboard(wx)
    accept(wx)
    pending = grant(wx)
    with ignore(wx, operation):
        unavailable(wx.client, "subscription", {"enabled": False})
        assert subscribe_status(wx)["remaining"] == 1
    assert cancel(wx)["remaining"] == 0
    assert wxpost(wx.client, "subscription", pending, 409)["code"] == "GRANT_CANCELLED"


@pytest.mark.parametrize(
    "operation",
    [
        "INSERT ON wechat_deliveries",
        "UPDATE OF remaining ON wechat_subscriptions",
    ],
)
def test_no_send_before_reservation_and_debit_both_persist(wx, operation):
    onboard(wx)
    accept(wx)
    accept(wx)
    issue(wx)
    wx.clock.now += 10 * MINUTE
    before = snapshot(wx)
    with ignore(wx, operation):
        for _ in range(2):
            with pytest.raises(sqlite3.IntegrityError):
                deliver(wx)
        assert not rows(wx) and not wx.gateway.deliveries
        assert subscribe_status(wx)["remaining"] == 2
        assert before == snapshot(wx)
    assert deliver(wx) == {"SENT": 1}
    assert len(wx.gateway.deliveries) == 1


def test_receipt_failure_keeps_day_claim_and_never_resends(wx):
    onboard(wx)
    accept(wx)
    accept(wx)
    issue(wx)
    wx.clock.now += 10 * MINUTE
    with ignore(wx, "UPDATE OF status ON wechat_deliveries"):
        with pytest.raises(sqlite3.IntegrityError):
            deliver(wx)
        assert rows(wx)[0]["status"] == "IN_FLIGHT"
    wx.clock.now += 10 * MINUTE
    assert deliver(wx) == {"DUPLICATE": 1}
    assert rows(wx)[0]["outcome"] == "NO_RECEIPT"
    assert subscribe_status(wx)["remaining"] == len(wx.gateway.deliveries) == 1


def test_dispatch_rejects_abbreviated_send_before_reading_settings(monkeypatch):
    monkeypatch.setattr("sys.argv", ["dispatch", "--s"])
    monkeypatch.setattr(
        "server.wechat.dispatch.Database", lambda *_: pytest.fail("unexpected database access")
    )
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 2
