"""M3 平台接入口，不模拟微信换证成功。验证已解析后的内部账号授权。"""

import pytest

from server.context import COOKIE_NAME, ApiError, Session, session_hash
from server.identity import platform

from .test_identity import API, register


def test_platform_identity_requires_confirmed_binding_and_rechecks_lock(client, clock, study):
    services = client.app.state.services
    _, who = register(client)
    session = Session(services, session_hash(client.cookies[COOKIE_NAME]))
    with services.database.transaction(write=True) as db:
        with pytest.raises(ApiError, match="确认关联"):
            platform.binding_target(db, session, clock.now, confirmed=False)
        target = platform.binding_target(db, session, clock.now, confirmed=True)
        assert target == who["account"]["id"]
        db.execute(
            """UPDATE accounts SET failures=5,failure_limit=5,lock_minutes=15,locked_until=?
                      WHERE id=?""",
            (clock.now + 100, target),
        )
        with pytest.raises(ApiError) as exc:
            platform.establish(db, session, target, clock.now)
        assert exc.value.code == "ACCOUNT_LOCKED"
        db.execute("UPDATE accounts SET disabled=1 WHERE id=?", (target,))
        clock.now += 100
        with pytest.raises(ApiError) as exc:
            platform.establish(db, session, target, clock.now)
        assert exc.value.code == "ACCOUNT_DISABLED"
        assert db.execute("SELECT count(*) FROM account_sessions").fetchone()[0] == 1
        db.execute("UPDATE accounts SET disabled=0 WHERE id=?", (target,))
        token, profile = platform.establish(db, session, target, clock.now)
        assert profile == who and token != client.cookies[COOKIE_NAME]
        assert Session(services, session_hash(token)).learner(db) == who["learnerId"]
    assert client.get(API + "/auth/me").status_code == 401


def test_platform_first_confirmation_has_no_default_password_or_implicit_privilege(client, clock):
    services = client.app.state.services
    session = Session(services, session_hash(client.cookies[COOKIE_NAME]))
    with services.database.transaction(write=True) as db:
        with pytest.raises(ApiError, match="首次登录"):
            platform.provision(db, "示例学习者", clock.now, confirmed=False)
        with pytest.raises(ApiError) as exc:
            platform.provision(db, "\u200b", clock.now, confirmed=True)
        assert exc.value.status == 422 and exc.value.code == "INVALID_DISPLAY_NAME"
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0
        uid = platform.provision(db, "示例学习者", clock.now, confirmed=True)
        token, profile = platform.establish(db, session, uid, clock.now)
        assert token and not profile["account"]["isAdmin"] and profile["qualification"] == "NONE"
        assert (
            db.execute("SELECT password_digest FROM accounts WHERE id=?", (uid,)).fetchone()[0] is None
        )
    result = client.post(
        API + "/auth/login",
        json={"username": profile["account"]["username"], "password": "example-only"},
    )
    assert result.status_code == 401
    with services.database.transaction() as db:
        assert db.execute("SELECT failures FROM accounts WHERE id=?", (uid,)).fetchone()[0] == 0
