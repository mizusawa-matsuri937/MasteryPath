import pytest

from server.wechat.adapter import Configuration
from tests.server.test_identity import register

from .conftest import current, onboard, start, wxpost


def test_explicit_enrollment_bound_to_current_session_and_redacts_platform_identity(wx):
    launch = start(wx)
    assert launch["status"] == "CONFIRM_REQUIRED"
    assert not current(wx.client)["account"]
    grant = {"ticket": launch["ticket"], "displayName": "合成用户", "confirm": False}
    assert wxpost(wx.client, "confirm", grant, 422)["code"] == "CONFIRM_REQUIRED"
    stranger = wx.new()
    grant["confirm"] = True
    assert wxpost(stranger, "confirm", grant, 403)["code"] == "ACCESS_DENIED"
    assert (
        wxpost(wx.client, "confirm", {**grant, "accountId": "untrusted"}, 422)["code"] == "INVALID_INPUT"
    )
    first = wxpost(wx.client, "confirm", grant)
    assert first["qualification"] == "NONE" and first["account"]["isAdmin"] is False
    assert first["account"]["displayName"] == "合成用户"
    assert "subject-a" not in str(first)
    assert wxpost(wx.client, "confirm", grant, 409)["code"] == "ALREADY_SIGNED_IN"
    other = wxpost(stranger, "login", {"code": wx.code()})
    assert other == first
    with wx.db.transaction() as db:
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM wechat_challenges").fetchone()[0] == 0
        assert "subject-a" not in str([dict(r) for r in db.execute("SELECT * FROM audit_events")])


def test_duplicate_and_expired_code_or_ticket_do_not_provision(wx):
    code = wx.code()
    event = wxpost(wx.client, "login", {"code": code})
    assert wxpost(wx.new(), "login", {"code": code}, 409)["code"] == "WECHAT_CODE_USED"
    wx.clock.now += 120_000
    assert (
        wxpost(
            wx.client,
            "confirm",
            {
                "ticket": event["ticket"],
                "displayName": "过期",
                "confirm": True,
            },
            410,
        )["code"]
        == "NEW_EXPIRED"
    )
    with wx.db.transaction() as db:
        assert not db.execute("SELECT 1 FROM accounts").fetchone()
        assert code != db.execute("SELECT code_hash FROM wechat_spent_codes").fetchone()[0]


def test_account_and_subject_each_bind_only_once(wx):
    _, account = register(wx.client)
    assert wxpost(wx.client, "bind", {"code": wx.code(), "confirm": True}) == account
    assert wxpost(wx.client, "bind", {"code": wx.code(), "confirm": True}) == account
    assert (
        wxpost(wx.client, "bind", {"code": wx.code("different"), "confirm": True}, 409)["code"]
        == "BINDING_CONFLICT"
    )
    stranger = wx.new()
    register(stranger, "second")
    assert (
        wxpost(stranger, "bind", {"code": wx.code(), "confirm": True}, 409)["code"] == "BINDING_CONFLICT"
    )
    assert (
        wxpost(wx.new(), "bind", {"code": wx.code(), "confirm": True}, 401)["code"] == "LOGIN_REQUIRED"
    )
    assert wxpost(wx.new(), "login", {"code": wx.code()})["account"] == account["account"]


def test_disable_during_code_exchange_rechecks_before_binding_and_holds_no_write_lock(wx):
    _, account = register(wx.client)

    def disable():
        with wx.db.transaction(write=True) as db:
            db.execute("UPDATE accounts SET disabled=1 WHERE id=?", (account["account"]["id"],))

    wx.gateway.exchange_hook = disable
    assert (
        wxpost(wx.client, "bind", {"code": wx.code(), "confirm": True}, 403)["code"]
        == "ACCOUNT_DISABLED"
    )
    with wx.db.transaction() as db:
        assert not db.execute("SELECT 1 FROM wechat_bindings").fetchone()


def test_failed_binding_rolls_back_first_account_and_keeps_valid_ticket(wx):
    grant = {"ticket": start(wx)["ticket"], "confirm": True, "displayName": "合成用户"}
    with wx.db.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER deny_binding BEFORE INSERT ON wechat_bindings
            BEGIN SELECT RAISE(ABORT, 'offline'); END;""")
    assert wxpost(wx.client, "confirm", grant, 503)["code"] == "STORAGE_UNAVAILABLE"
    with wx.db.transaction(write=True) as db:
        assert not db.execute("SELECT 1 FROM accounts").fetchone()
        db.execute("DROP TRIGGER deny_binding")
    assert wxpost(wx.client, "confirm", grant)["account"]


def test_unconfigured_or_failed_exchange_keeps_password_entry(wx):
    assert wxpost(wx.client, "login", {"code": "expired"}, 422)["code"] == "WECHAT_CODE_INVALID"
    wx.gateway.config = Configuration()
    assert wx.client.get("/api/v1/wechat/status").json()["loginAvailable"] is False
    assert wxpost(wx.client, "login", {"code": wx.code()}, 503)["code"] == "WECHAT_UNAVAILABLE"
    assert register(wx.client)[1]["account"]


@pytest.mark.parametrize("disabled", [True, False])
def test_lock_and_disable_block_existing_platform_account(wx, disabled):
    account = onboard(wx)
    with wx.db.transaction(write=True) as db:
        db.execute(
            """UPDATE accounts SET disabled=?,locked_until=?,failures=5,failure_limit=5,
               lock_minutes=15 WHERE id=?""",
            (disabled, wx.clock.now + 900_000, account["account"]["id"]),
        )
    stranger = wx.new()
    data = wxpost(stranger, "login", {"code": wx.code()}, 403 if disabled else 423)
    assert data["code"] == ("ACCOUNT_DISABLED" if disabled else "ACCOUNT_LOCKED")
    assert current(stranger)["account"] is None
