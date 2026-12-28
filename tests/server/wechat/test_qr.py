from tests.server.test_identity import register

from .conftest import current, onboard, wxpost


def challenge(browser, purpose="LOGIN"):
    result = wxpost(browser, "qr", {"purpose": purpose})
    assert result["payload"] == "masterypath://wechat/" + result["challengeId"]
    return {"challengeId": result["challengeId"]}


def approve(wx, qr, status=200, subject="subject-a"):
    return wxpost(wx.client, "qr/confirm", {**qr, "confirm": True, "code": wx.code(subject)}, status)


def test_mobile_approval_needs_original_browser_and_is_single_use(wx):
    user = onboard(wx)
    browser, third = wx.new(), wx.new()
    qr = challenge(browser)
    assert wxpost(browser, "qr/preview", qr, 403)["code"] == "ACCESS_DENIED"
    assert wxpost(wx.client, "qr/preview", qr)["purpose"] == "LOGIN"
    assert wxpost(browser, "qr/poll", qr) == {"status": "PENDING"}
    assert wxpost(third, "qr/poll", qr, 403)["code"] == "ACCESS_DENIED"
    assert approve(wx, qr, 409, "subject-wrong")["code"] == "WECHAT_NOT_BOUND"
    assert approve(wx, qr) == {"status": "APPROVED"}
    assert current(browser)["account"] is None
    assert approve(wx, qr, 409)["code"] == "QR_USED"
    assert wxpost(browser, "qr/poll", qr) == {"status": "APPROVED", "identity": user}
    assert current(browser) == user
    assert wxpost(browser, "qr/poll", qr, 403)["code"] == "ACCESS_DENIED"


def test_approved_binding_requires_confirmed_target_and_only_becomes_effective_on_poll(wx):
    browser = wx.new()
    _, target = register(browser)
    qr = challenge(browser, "BIND")
    preview = wxpost(wx.client, "qr/preview", qr)
    assert preview["displayName"] == target["account"]["displayName"]
    assert "accountId" not in preview
    assert approve(wx, qr)["status"] == "APPROVED"
    assert not browser.get("/api/v1/wechat/status").json()["linked"]
    assert wxpost(browser, "qr/poll", qr)["identity"] == target
    assert wxpost(wx.client, "login", {"code": wx.code()}) == target


def test_expired_replaced_and_cancelled_challenges_are_invalid(wx):
    onboard(wx)
    browser = wx.new()
    previous = challenge(browser)
    nxt = challenge(browser)
    assert approve(wx, previous, 409)["code"] == "QR_CANCELLED"
    approve(wx, nxt)
    wxpost(browser, "qr/cancel", nxt, 204)
    assert wxpost(browser, "qr/poll", nxt, 409)["code"] == "QR_CANCELLED"
    expires = challenge(browser)
    wx.clock.now += 120_000
    assert approve(wx, expires, 410)["code"] == "QR_EXPIRED"
    assert current(browser)["account"] is None


def test_disabled_after_scan_cannot_log_in_or_approve_another_identity(wx):
    user = onboard(wx)
    browser = wx.new()
    qr = challenge(browser)
    approve(wx, qr)
    with wx.db.transaction(write=True) as db:
        db.execute("UPDATE accounts SET disabled=1 WHERE id=?", (user["account"]["id"],))
    assert wxpost(browser, "qr/poll", qr, 403)["code"] == "ACCOUNT_DISABLED"
    assert current(browser)["account"] is None
