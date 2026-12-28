"""Mini Program exchange, explicit first-use confirmation and two-device approval."""

from secrets import compare_digest, randbelow
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import Field

from server.context import ApiError, Current, Session, denied, session_hash, timestamp
from server.identity import platform, require_account, sessions
from server.inputs import Input

from . import challenges as auth
from .adapter import Gateway
from .persistence import write_one

router = APIRouter()


class ConfirmNew(Input):
    ticket: auth.ChallengeId
    displayName: str = Field(min_length=1, max_length=60)
    confirm: bool


class ConfirmBinding(auth.Code):
    confirm: bool


class Challenge(Input):
    challengeId: auth.ChallengeId


class Approve(Challenge, ConfirmBinding):
    pass


class Poll(Challenge):
    pairingCode: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


class Purpose(Input):
    purpose: Literal["LOGIN", "BIND"]


def _login_page(account_id: str | None):
    if account_id:
        raise ApiError(409, "ALREADY_SIGNED_IN", "已登录账号，请先退出或在账号页关联微信。")


@router.post("/login")
def login(data: auth.Code, session: Current, gateway: Gateway, request: Request, response: Response):
    with session.transaction() as (db, learner):
        _login_page(auth.current_account(db, learner))
    subject = auth.exchange(session, gateway, data.code)
    with session.transaction(write=True) as (db, learner):
        _login_page(auth.current_account(db, learner))
        now = session.services.clock()
        account = auth.owner(db, gateway.config.app_id, subject)
        if not account:
            ticket, expiry = auth.create(db, session, gateway, "NEW", now, subject=subject)
            return {"status": "CONFIRM_REQUIRED", "ticket": ticket, "expiresAt": expiry}
        token, result = platform.establish(db, session, account, now)
    sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return result


@router.post("/confirm")
def confirm(data: ConfirmNew, session: Current, gateway: Gateway, request: Request, response: Response):
    auth.confirmed(data.confirm)
    with session.transaction(write=True) as (db, learner):
        _login_page(auth.current_account(db, learner))
        now = session.services.clock()
        ticket = auth.read(db, gateway, data.ticket, now, purpose="NEW", owner_session=session)
        app, subject = ticket["app_id"], ticket["subject"]
        if auth.owner(db, app, subject):
            raise auth.conflict()
        account = platform.provision(db, data.displayName, now, confirmed=True)
        auth.link(db, app, account, subject, now)
        token, result = platform.establish(db, session, account, now)
        write_one(db, "DELETE FROM wechat_challenges WHERE digest=?", (ticket["digest"],))
    sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return result


@router.post("/bind")
def bind(data: ConfirmBinding, session: Current, gateway: Gateway):
    auth.confirmed(data.confirm)
    with session.transaction() as (db, _):
        original = auth.target(db, session, session.services.clock())
    subject = auth.exchange(session, gateway, data.code)
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        account = auth.target(db, session, now)
        if account != original:
            raise denied()
        auth.link(db, gateway.config.app_id, account, subject, now)
        return sessions.identity(db, learner, session.digest, now)


@router.post("/qr")
def qr(data: Purpose, session: Current, gateway: Gateway):
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        account = auth.current_account(db, learner)
        if data.purpose == "LOGIN":
            _login_page(account)
        else:
            account = auth.target(db, session, now)
            if auth.binding(db, gateway.config.app_id, account):
                raise auth.conflict()
        token, expiry = auth.create(db, session, gateway, data.purpose, now, account_id=account)
        return {
            "challengeId": token,
            "purpose": data.purpose,
            "payload": "masterypath://wechat/" + token,
            "expiresAt": expiry,
        }


def _scan(db, session, gateway, token, now):
    challenge = auth.read(db, gateway, token, now)
    if challenge["owner_digest"] == session.digest:
        raise denied()
    if challenge["status"] != "WAITING":
        raise ApiError(409, "QR_USED", "该码已被确认，请恢复网页或重新扫码。")
    browser = Session(session.services, challenge["owner_digest"])
    # The mobile caller was checked by session.transaction. An expired or
    # disabled peer must not be interpreted as the phone's own login failure.
    try:
        learner = browser.learner(db)
        label = None
        if challenge["purpose"] == "BIND":
            if auth.target(db, browser, now) != challenge["account_id"]:
                raise denied()
            label = require_account(db, learner)["display_name"]
        else:
            _login_page(auth.current_account(db, learner))
    except ApiError as exc:
        if exc.code in {"SESSION_REQUIRED", "ACCOUNT_DISABLED", "ACCOUNT_LOCKED", "LOGIN_REQUIRED"}:
            raise ApiError(409, "QR_CANCELLED", "网页身份已变化，请刷新网页后重新扫码。") from None
        raise
    return challenge, label


@router.post("/qr/preview")
def preview(data: Challenge, session: Current, gateway: Gateway):
    with session.transaction() as (db, _):
        challenge, name = _scan(db, session, gateway, data.challengeId, session.services.clock())
        return {
            "purpose": challenge["purpose"],
            "displayName": name,
            "expiresAt": timestamp(challenge["expires_at"]),
        }


@router.post("/qr/confirm")
def approve(data: Approve, session: Current, gateway: Gateway):
    auth.confirmed(data.confirm)
    with session.transaction() as (db, _):
        _scan(db, session, gateway, data.challengeId, session.services.clock())
    subject = auth.exchange(session, gateway, data.code)
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        challenge, _ = _scan(db, session, gateway, data.challengeId, now)
        app = gateway.config.app_id
        pairing = None
        if challenge["purpose"] == "LOGIN":
            account = auth.target(db, session, now)
            if auth.binding(db, app, account) != subject:
                raise ApiError(409, "WECHAT_NOT_BOUND", "请先在小程序登录当前微信关联的账号。")
        else:
            account = challenge["account_id"]
            scanner = auth.current_account(db, learner)
            if scanner and scanner != account:
                raise auth.conflict()
            auth.verify_link(db, app, account, subject)
            pairing = f"{randbelow(1_000_000):06d}"
        write_one(
            db,
            """UPDATE wechat_challenges SET status='APPROVED',account_id=?,subject=?,scanner_digest=?,pairing_hash=?
               WHERE digest=?""",
            (
                account,
                subject,
                session.digest,
                session_hash(data.challengeId + ":" + pairing) if pairing else None,
                challenge["digest"],
            ),
        )
    result = {"status": "APPROVED"}
    if pairing:
        result["pairingCode"] = pairing
    return result


def _pairing(db, row, data):
    # Seeing a QR is not enough to bind an account. Only the phone receives the
    # six digits. The browser that requested the code must confirm them.
    expected = session_hash(data.challengeId + ":" + data.pairingCode)
    if row["pairing_hash"] and compare_digest(expected, row["pairing_hash"]):
        return None
    errors = row["pairing_errors"] + 1
    if errors >= 5:
        write_one(
            db,
            """UPDATE wechat_challenges SET pairing_errors=5,status='CANCELLED',subject=NULL,
               pairing_hash=NULL WHERE digest=?""",
            (row["digest"],),
        )
        return ApiError(409, "QR_CANCELLED", "配对码错误次数已达上限，请重新扫码。")
    write_one(
        db, "UPDATE wechat_challenges SET pairing_errors=? WHERE digest=?", (errors, row["digest"])
    )
    return ApiError(422, "PAIRING_MISMATCH", "配对码不正确，请在小程序查看后重试。")


@router.post("/qr/poll")
def poll(data: Poll, session: Current, gateway: Gateway, request: Request, response: Response):
    token = None
    mismatch = None
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        row = auth.read(db, gateway, data.challengeId, now, owner_session=session)
        if row["status"] == "WAITING":
            return {"status": "PENDING"}
        app, subject, account = row["app_id"], row["subject"], row["account_id"]
        scanner = Session(session.services, row["scanner_digest"])
        try:
            scanner.learner(db)
        except ApiError as exc:
            if exc.code == "SESSION_REQUIRED" or (
                row["purpose"] == "BIND" and exc.code == "ACCOUNT_DISABLED"
            ):
                raise ApiError(409, "QR_CANCELLED", "小程序身份已变化，请重新扫码。") from None
            raise
        if row["purpose"] == "LOGIN":
            _login_page(auth.current_account(db, learner))
            if auth.target(db, scanner, now) != account or auth.binding(db, app, account) != subject:
                raise denied()
            token, identity = platform.establish(db, session, account, now)
        else:
            if auth.target(db, session, now) != account:
                raise denied()
            if not data.pairingCode:
                return {"status": "CONFIRM_BINDING"}
            mismatch = _pairing(db, row, data)
            if mismatch is None:
                auth.link(db, app, account, subject, now)
                identity = sessions.identity(db, learner, session.digest, now)
        if mismatch is None:
            write_one(
                db,
                """UPDATE wechat_challenges SET status='CONSUMED',subject=NULL,pairing_hash=NULL
                   WHERE digest=?""",
                (row["digest"],),
            )
    # Commit the error count before returning the validation failure.
    if mismatch is not None:
        raise mismatch
    if token:
        sessions.cookie(request, response, token, sessions.LOGIN_SECONDS)
    return {"status": "APPROVED", "identity": identity}


@router.post("/qr/cancel", status_code=204)
def cancel(data: Challenge, session: Current, gateway: Gateway):
    with session.transaction(write=True) as (db, _):
        row = auth.read(db, gateway, data.challengeId, session.services.clock(), owner_session=session)
        write_one(
            db,
            "UPDATE wechat_challenges SET status='CANCELLED',subject=NULL,pairing_hash=NULL WHERE digest=?",
            (row["digest"],),
        )
