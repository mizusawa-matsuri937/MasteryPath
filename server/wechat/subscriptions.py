"""The local ledger mirrors one-time template grants. WeChat makes the final authorization decision."""

from typing import Literal

from fastapi import APIRouter

from server.context import ApiError, Current, denied, session_hash
from server.identity import audit, require_account
from server.inputs import Input

from . import challenges as auth
from .adapter import Gateway
from .persistence import ensure_none, write_one

router = APIRouter()


class Subscription(Input):
    enabled: bool
    grantId: auth.ChallengeId | None = None
    result: Literal["accept", "reject", "ban", "filter"] | None = None


def _status(db, learner, gateway):
    config = gateway.config
    account = auth.current_account(db, learner)
    linked = bool(account and auth.binding(db, config.app_id, account))
    quota = 0
    if linked and config.template_id:
        row = db.execute(
            """SELECT remaining FROM wechat_subscriptions
               WHERE app_id=? AND account_id=? AND template_id=?""",
            (config.app_id, account, config.template_id),
        ).fetchone()
        quota = row[0] if row else 0
    return {
        "loginAvailable": config.enabled,
        "templateId": config.template_id,
        "linked": linked,
        "subscribed": quota > 0,
        "remaining": quota,
    }


@router.get("/status")
def status(session: Current, gateway: Gateway):
    with session.transaction() as (db, learner):
        return _status(db, learner, gateway)


def _check_template(gateway):
    gateway.require_login()
    if not gateway.config.template_id:
        raise ApiError(503, "TEMPLATE_UNAVAILABLE", "尚未配置提醒模板，仍可查看站内复习清单。")


@router.post("/subscription/challenge")
def grant(data: auth.Code, session: Current, gateway: Gateway):
    _check_template(gateway)
    app = gateway.config.app_id
    with session.transaction() as (db, _):
        account = auth.target(db, session, session.services.clock())
        if not auth.binding(db, app, account):
            raise ApiError(409, "WECHAT_NOT_BOUND", "请先关联当前微信身份。")
    subject = auth.exchange(session, gateway, data.code)
    with session.transaction(write=True) as (db, _):
        now = session.services.clock()
        if auth.target(db, session, now) != account or auth.binding(db, app, account) != subject:
            raise auth.conflict()
        token, expires = auth.create(
            db,
            session,
            gateway,
            "GRANT",
            now,
            account_id=account,
            template_id=gateway.config.template_id,
        )
        return {"grantId": token, "templateId": gateway.config.template_id, "expiresAt": expires}


def _cancel(db, account, learner, now):
    # A delayed acceptance on another device cannot revive a cancelled authorization.
    pending = db.execute(
        """UPDATE wechat_challenges SET status='CANCELLED' WHERE
           purpose='GRANT' AND account_id=? AND status IN ('WAITING','APPROVED')""",
        (account,),
    ).rowcount
    revoked = db.execute(
        """UPDATE wechat_subscriptions SET remaining=0,revision=revision+1,updated_at=?
           WHERE account_id=? AND remaining>0""",
        (now, account),
    ).rowcount
    ensure_none(
        db,
        """SELECT 1 FROM wechat_challenges WHERE purpose='GRANT'
           AND account_id=? AND status IN ('WAITING','APPROVED')""",
        (account,),
    )
    ensure_none(db, "SELECT 1 FROM wechat_subscriptions WHERE account_id=? AND remaining>0", (account,))
    if pending or revoked:
        audit(db, learner, "WECHAT_UNSUBSCRIBED", account, now, reason="取消微信复习摘要")


@router.post("/subscription")
def subscribe(data: Subscription, session: Current, gateway: Gateway):
    with session.transaction(write=True) as (db, learner):
        account = require_account(db, learner)["id"]
        now = session.services.clock()
        if not data.enabled:
            if data.grantId or data.result:
                raise ApiError(422, "INVALID_INPUT", "取消提醒不需要授权凭证。")
            _cancel(db, account, learner, now)
            return _status(db, learner, gateway)

        _check_template(gateway)
        if not data.grantId or not data.result:
            raise ApiError(422, "CONFIRM_REQUIRED", "请在微信中确认订阅。")
        auth.target(db, session, now)
        row = auth.read(
            db, gateway, data.grantId, now, purpose="GRANT", owner_session=session, allow_consumed=True
        )
        app, template = gateway.config.app_id, gateway.config.template_id
        if row["account_id"] != account or not auth.binding(db, app, account):
            raise denied()
        if row["template_id"] != template:
            raise ApiError(409, "TEMPLATE_CHANGED", "提醒模板已变更，请重新订阅。")
        if row["status"] == "CONSUMED":
            if data.result != row["decision"]:
                raise ApiError(409, "GRANT_USED", "已处理该次授权，请重新发起。")
            return _status(db, learner, gateway)
        write_one(
            db,
            "UPDATE wechat_challenges SET status='CONSUMED',decision=? WHERE digest=?",
            (data.result, session_hash(data.grantId)),
        )
        if data.result == "accept":
            write_one(
                db,
                """INSERT INTO wechat_subscriptions(
                    app_id,account_id,template_id,remaining,revision,updated_at
                   ) VALUES (?,?,?,1,1,?) ON CONFLICT(app_id,account_id) DO UPDATE SET
                   template_id=excluded.template_id,remaining=CASE
                    WHEN template_id=excluded.template_id THEN remaining+1 ELSE 1 END,
                   revision=revision+1,updated_at=excluded.updated_at""",
                (app, account, template, now),
            )
            audit(db, learner, "WECHAT_SUBSCRIBED", account, now, reason="微信复习摘要一次性授权")
        else:
            _cancel(db, account, learner, now)
            audit(db, learner, "WECHAT_DECLINED", account, now, reason="微信复习摘要未授权")
        return _status(db, learner, gateway)
