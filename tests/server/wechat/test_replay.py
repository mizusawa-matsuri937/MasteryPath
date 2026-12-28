"""Print an auditable, synthetic multi-day replay with -s. No identifiers or payloads."""

import json

from server.review.schedule import DAY, MINUTE
from server.wechat.adapter import ProviderFailure
from server.wechat.dispatch import receipt

from .conftest import onboard
from .test_subscriptions import accept, deliver, due, issue, rows, snapshot, subscribe_status


def test_delivery_replay_across_four_beijing_days(wx):
    """Reuse the same two due points throughout failures and a platform refusal."""
    onboard(wx)
    issue(wx, 2)
    before = snapshot(wx)
    wx.clock.now += 10 * MINUTE
    report = []

    def check(expected, sent, remaining):
        assert deliver(wx) == {expected: 1}
        record = rows(wx)[-1]
        assert record["status"] == expected
        assert len(wx.gateway.deliveries) == sent
        assert subscribe_status(wx)["remaining"] == remaining
        assert len(due(wx)) == record["point_count"] == 2
        assert snapshot(wx) == before
        report.append(
            {key: record[key] for key in ("day", "point_count", "status", "attempted", "outcome")}
        )

    check("UNAUTHORIZED", 0, 0)
    wx.clock.now += DAY
    accept(wx)
    accept(wx)
    wx.gateway.ready = False
    check("PRECHECK_FAILED", 0, 2)
    wx.gateway.ready = True
    check("SENT", 1, 1)
    assert deliver(wx) == {"DUPLICATE": 1}

    def failure():
        raise ProviderFailure("UNAVAILABLE")

    wx.clock.now += DAY
    wx.gateway.send_hook = failure
    check("FAILED", 2, 0)
    assert deliver(wx) == {"DUPLICATE": 1}
    assert not receipt(wx.db, rows(wx)[-1]["id"], "ACCEPTED", wx.clock.now)

    def refused():
        # A new grant while sending must survive this old provider decision.
        accept(wx)
        raise ProviderFailure("UNAUTHORIZED")

    wx.clock.now += DAY
    accept(wx)
    wx.gateway.send_hook = refused
    check("UNAUTHORIZED", 3, 1)
    assert deliver(wx) == {"DUPLICATE": 1}
    assert len(rows(wx)) == 4
    print(json.dumps(report, ensure_ascii=False))
