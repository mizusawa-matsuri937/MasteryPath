"""Daily Beijing-time review reminders. This module exposes no HTTP send or receipt endpoint."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from sqlite3 import Connection

from server.context import Clock, identifier, system_time, timestamp
from server.db import Database
from server.identity import require_account
from server.review.schedule import BEIJING_OFFSET, due

from .adapter import ProviderFailure, WeChat, provider
from .persistence import ensure_none, write_one


@dataclass(frozen=True)
class Plan:
    day: str
    count: int
    status: str
    subject: str | None = field(default=None, repr=False)
    revision: int | None = None


def _plan(db: Connection, account_id: str, now: int, gateway: WeChat) -> Plan:
    day = timestamp(now + BEIJING_OFFSET)[:10]
    if db.execute(
        "SELECT 1 FROM wechat_deliveries WHERE account_id=? AND day=? AND attempted=1",
        (account_id, day),
    ).fetchone():
        return Plan(day, 0, "DUPLICATE")
    app, template = gateway.config.app_id, gateway.config.template_id
    row = db.execute(
        """SELECT a.learner_id,a.disabled,b.subject,s.remaining,s.revision
           FROM accounts a
           LEFT JOIN wechat_bindings b ON b.account_id=a.id AND b.app_id=?
           LEFT JOIN wechat_subscriptions s ON s.account_id=a.id AND s.app_id=b.app_id AND s.template_id=?
           WHERE a.id=?""",
        (app, template, account_id),
    ).fetchone()
    if not row or row["disabled"]:
        return Plan(day, 0, "DISABLED")
    learner = row["learner_id"]
    require_account(db, learner)
    count = len({(item["scopeId"], item["pointId"]) for item in due(db, learner, now)})
    if not count:
        return Plan(day, 0, "NOT_DUE")
    if not template:
        return Plan(day, count, "PRECHECK_FAILED")
    if not row["subject"] or not row["remaining"]:
        return Plan(day, count, "UNAUTHORIZED")
    return Plan(day, count, "READY", row["subject"], row["revision"])


def _reserve(
    db: Connection, account_id: str, now: int, gateway: WeChat, prepared: bool
) -> tuple[str, Plan, str | None]:
    # Recheck live authorization, date and due rounds after retrieving the access
    # token. In particular, cancellation while waiting for WeChat wins.
    plan = _plan(db, account_id, now, gateway)
    if not plan.count:
        return plan.status, plan, None
    status = plan.status
    if status == "READY":
        status = "IN_FLIGHT" if prepared else "PRECHECK_FAILED"
    app, template = gateway.config.app_id, gateway.config.template_id
    attempt = status == "IN_FLIGHT"
    delivery = identifier()
    write_one(
        db,
        """INSERT INTO wechat_deliveries(
             id,day,account_id,app_id,template_id,subscription_revision,point_count,status,
             attempted,created_at,completed_at,outcome
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(account_id,day) DO UPDATE SET
             id=excluded.id,app_id=excluded.app_id,template_id=excluded.template_id,
             subscription_revision=excluded.subscription_revision,point_count=excluded.point_count,
             status=excluded.status,attempted=excluded.attempted,created_at=excluded.created_at,
             completed_at=excluded.completed_at,outcome=excluded.outcome
           WHERE wechat_deliveries.attempted=0""",
        (
            delivery,
            plan.day,
            account_id,
            app,
            template,
            plan.revision,
            plan.count,
            status,
            int(attempt),
            now,
            None if attempt else now,
            None if attempt else status,
        ),
    )
    if attempt:
        write_one(
            db,
            """UPDATE wechat_subscriptions SET remaining=remaining-1,revision=revision+1,updated_at=?
               WHERE account_id=? AND app_id=? AND template_id=? AND revision=? AND remaining>0""",
            (now, account_id, app, template, plan.revision),
        )
    return status, plan, delivery


def receipt(database: Database, delivery_id: str, outcome: str, now: int) -> bool:
    """Apply a trusted provider response once. A duplicate or unknown result has no side effects."""
    allowed = {
        "ACCEPTED",
        "UNAUTHORIZED",
        "CREDENTIAL_EXPIRED",
        "REJECTED",
        "INVALID_RESPONSE",
        "HTTP_ERROR",
        "UNAVAILABLE",
        "NOT_CONFIGURED",
        "INVALID_REQUEST",
    }
    if outcome not in allowed:
        raise ValueError("未知的投递结果。")
    status = {"ACCEPTED": "SENT", "UNAUTHORIZED": "UNAUTHORIZED"}.get(outcome, "FAILED")
    with database.transaction(write=True) as db:
        row = db.execute(
            "SELECT * FROM wechat_deliveries WHERE id=? AND status='IN_FLIGHT'", (delivery_id,)
        ).fetchone()
        if not row:
            return False
        write_one(
            db,
            """UPDATE wechat_deliveries SET status=?,outcome=?,completed_at=?
               WHERE id=? AND status='IN_FLIGHT'""",
            (status, outcome, now, delivery_id),
        )
        if status == "UNAUTHORIZED":
            # Do not remove a newer grant accepted while the request was in flight.
            prior = (
                row["account_id"],
                row["app_id"],
                row["template_id"],
                row["subscription_revision"] + 1,
            )
            db.execute(
                """UPDATE wechat_subscriptions SET remaining=0,revision=revision+1,updated_at=?
                   WHERE account_id=? AND app_id=? AND template_id=? AND revision=?""",
                (now, *prior),
            )
            ensure_none(
                db,
                """SELECT 1 FROM wechat_subscriptions
                   WHERE account_id=? AND app_id=? AND template_id=? AND revision=?""",
                prior,
            )
    return True


def _deliver(database: Database, account_id: str, gateway: WeChat, clock: Clock, send: bool) -> str:
    with database.transaction() as db:
        plan = _plan(db, account_id, clock(), gateway)
    if not send or not plan.count:
        return plan.status

    credential = None
    if plan.status == "READY":
        try:
            credential = gateway.prepare()
        except ProviderFailure:
            pass  # A check failed before any send. A later run may safely retry.

    with database.transaction(write=True) as db:
        status, latest, delivery = _reserve(db, account_id, clock(), gateway, bool(credential))
    if status != "IN_FLIGHT":
        return status

    try:
        gateway.send(credential, latest.subject, latest.count)
        outcome = "ACCEPTED"
    except ProviderFailure as exc:
        outcome = exc.outcome
    receipt(database, delivery, outcome, clock())
    return {"ACCEPTED": "SENT", "UNAUTHORIZED": "UNAUTHORIZED"}.get(outcome, "FAILED")


def dispatch(
    database: Database, gateway: WeChat, clock: Clock = system_time, *, send: bool = False
) -> dict:
    now = clock()
    with database.transaction(write=send) as db:
        if send:
            # A process interruption cannot justify a second send. Preserve a
            # record of the unknown result without releasing the daily claim.
            db.execute(
                """UPDATE wechat_deliveries SET status='FAILED',outcome='NO_RECEIPT',completed_at=?
                   WHERE status='IN_FLIGHT' AND created_at<=?""",
                (now, now - 600_000),
            )
            ensure_none(
                db,
                "SELECT 1 FROM wechat_deliveries WHERE status='IN_FLIGHT' AND created_at<=?",
                (now - 600_000,),
            )
        accounts = db.execute(
            """SELECT DISTINCT a.id FROM accounts a JOIN review_rounds r ON a.learner_id=r.learner_id
               WHERE r.status='SCHEDULED' AND r.due_at<=?""",
            (now,),
        ).fetchall()
    totals = Counter(_deliver(database, row["id"], gateway, clock, send) for row in accounts)
    return {"dryRun": not send, "counts": dict(totals)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--send", action="store_true", help="明确授权后才实际投递")
    args = parser.parse_args()
    database = Database(args.database)
    if not database.path.is_file():
        parser.error("请先初始化指定的数据库。")
    gateway = provider()
    if args.send and not gateway.config.template_id:
        parser.error("微信应用或摘要模板未配置，未发出消息。")
    report = dispatch(database, gateway, send=args.send)
    print(json.dumps(report, ensure_ascii=False))
    if args.send and ({"PRECHECK_FAILED", "FAILED"} & report["counts"].keys()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
