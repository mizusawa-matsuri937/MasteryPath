"""教师申请、审核、站内通知和管理。证明按权单独获取，不进入列表或审计日志。"""

import json
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Response, UploadFile
from PIL import Image
from pydantic import Field
from pypdf import PdfReader

from server.context import ApiError, Current, denied, identifier, timestamp
from server.inputs import Input, has_content
from server.review.schedule import parse_instant

from . import accounts, audit, notify, passwords, require_account, require_admin
from .accounts import APPLICATIONS, application_view, management_view

router = APIRouter()
PROOF_LIMIT = 5 * 1024 * 1024


class Decision(Input):
    decision: Literal["APPROVED", "REJECTED"]
    reason: str = Field(default="", max_length=500, pattern=r"^[^\x00]*$")


class Status(Input):
    disabled: bool
    reason: passwords.Reason


def _proof(name: str, content: bytes) -> str:
    invalid = ApiError(422, "INVALID_PROOF", "请提供可正常打开的 PDF、PNG 或 JPEG 工作证明。")
    if not 1 <= len(name) <= 180 or any(c in name for c in ("/", "\\")) or not name.isprintable():
        raise invalid
    if not content:
        raise invalid
    if len(content) > PROOF_LIMIT:
        raise ApiError(413, "PROOF_TOO_LARGE", "证明不能超过 5 MiB。")
    ext = Path(name).suffix.lower()
    try:
        if ext == ".pdf" and content.startswith(b"%PDF-"):
            reader = PdfReader(BytesIO(content), strict=True)
            if not reader.is_encrypted and len(reader.pages):
                return "application/pdf"
        elif ext in (".jpg", ".jpeg", ".png"):
            with Image.open(BytesIO(content), formats=["PNG" if ext == ".png" else "JPEG"]) as picture:
                if picture.width * picture.height > 30_000_000:
                    raise invalid
                picture.verify()
            with Image.open(BytesIO(content)) as picture:
                picture.load()
            return "image/png" if ext == ".png" else "image/jpeg"
    except Exception:  # noqa: BLE001 - 解码库异常不应向客户端回显材料内容。
        raise invalid from None
    raise invalid


def _application(db: Connection, application: str) -> Row:
    row = db.execute(APPLICATIONS + " WHERE t.id=?", (application,)).fetchone()
    if not row:
        raise denied()
    return row


def _eligible(db: Connection, learner: str) -> Row:
    account = require_account(db, learner)
    if account["qualification"] == "APPROVED":
        raise ApiError(409, "ALREADY_QUALIFIED", "已取得教师资格。")
    if account["qualification"] == "PENDING":
        raise ApiError(409, "APPLICATION_PENDING", "已有待审申请，请等待审核。")
    return account


@router.post("/teacher-applications", status_code=201)
def apply(
    session: Current,
    proof: Annotated[UploadFile, File()],
    statement: Annotated[str, Form(max_length=1000)],
):
    with session.transaction() as (db, learner):
        _eligible(db, learner)
    if not has_content(statement) or "\x00" in statement:
        raise ApiError(422, "STATEMENT_REQUIRED", "请填写工作证明说明。")
    name = (proof.filename or "").strip()
    content = proof.file.read(PROOF_LIMIT + 1)
    media = _proof(name, content)
    with session.transaction(write=True) as (db, learner):
        user = _eligible(db, learner)
        aid, now = identifier(), session.services.clock()
        db.execute(
            """INSERT INTO teacher_applications
                      (id,account_id,status,statement,proof_name,media_type,proof,submitted_at)
                      VALUES(?,?,'PENDING',?,?,?,?,?)""",
            (aid, user["id"], statement.strip(), name, media, content, now),
        )
        db.execute("UPDATE accounts SET qualification='PENDING' WHERE id=?", (user["id"],))
        audit(
            db,
            learner,
            "TEACHER_APPLIED",
            aid,
            now,
            reason="提交教师资格申请",
            before={"qualification": user["qualification"]},
            after={"qualification": "PENDING"},
        )
        return application_view(_application(db, aid))


@router.get("/teacher-applications/{application}/proof")
def proof(application: str, session: Current):
    with session.transaction() as (db, learner):
        user = require_account(db, learner)
        row = _application(db, application)
        if user["id"] != row["account_id"] and not user["is_admin"]:
            raise denied()
        source = db.execute(
            "SELECT media_type,proof FROM teacher_applications WHERE id=?", (application,)
        ).fetchone()
        return Response(
            source["proof"],
            media_type=source["media_type"],
            headers={
                "Content-Disposition": "inline; filename*=UTF-8''" + quote(row["proof_name"], safe=""),
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
                "X-Content-Type-Options": "nosniff",
            },
        )


@router.get("/admin/teacher-applications")
def applications(session: Current, status: Literal["PENDING", "APPROVED", "REJECTED"] | None = None):
    with session.transaction() as (db, learner):
        require_admin(db, learner)
        rows = db.execute(
            APPLICATIONS
            + """ WHERE (? IS NULL OR t.status=?)
                        ORDER BY t.submitted_at DESC,t.rowid DESC""",
            (status, status),
        )
        return {"items": [application_view(r) for r in rows]}


@router.post("/admin/teacher-applications/{application}/decision")
def decide(application: str, data: Decision, session: Current):
    with session.transaction(write=True) as (db, learner):
        admin = require_admin(db, learner)
        row = _application(db, application)
        if admin["id"] == row["account_id"]:
            raise denied()
        if row["status"] != "PENDING":
            raise ApiError(409, "ALREADY_REVIEWED", "申请已处理，请刷新记录。")
        if data.decision == "REJECTED" and not has_content(data.reason):
            raise ApiError(422, "REASON_REQUIRED", "驳回时须填写原因。")
        reason = data.reason if has_content(data.reason) else "已核验申请人提交的工作证明。"
        now = session.services.clock()
        db.execute(
            """UPDATE teacher_applications SET status=?,reviewer_id=?,reason=?,decided_at=?
                      WHERE id=? AND status='PENDING'""",
            (data.decision, admin["id"], reason, now, application),
        )
        db.execute("UPDATE accounts SET qualification=? WHERE id=?", (data.decision, row["account_id"]))
        title = "教师资格已通过" if data.decision == "APPROVED" else "教师资格申请未通过"
        notify(db, row["account_id"], title, reason, now)
        audit(
            db,
            learner,
            "TEACHER_REVIEWED",
            application,
            now,
            reason=reason,
            before={"qualification": "PENDING"},
            after={"qualification": data.decision},
        )
        return application_view(_application(db, application))


def _notice(row: Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "message": row["message"],
        "createdAt": timestamp(row["created_at"]),
        "readAt": timestamp(row["read_at"]) if row["read_at"] is not None else None,
    }


@router.get("/notifications")
def notifications(session: Current):
    with session.transaction() as (db, learner):
        user = require_account(db, learner)
        rows = db.execute(
            "SELECT * FROM notifications WHERE account_id=? ORDER BY created_at DESC,rowid DESC",
            (user["id"],),
        )
        return {"items": [_notice(r) for r in rows]}


@router.post("/notifications/{notice}/read")
def mark_read(notice: str, session: Current):
    with session.transaction(write=True) as (db, learner):
        user = require_account(db, learner)
        result = db.execute(
            "UPDATE notifications SET read_at=coalesce(read_at,?) WHERE id=? AND account_id=?",
            (session.services.clock(), notice, user["id"]),
        )
        if not result.rowcount:
            raise denied()
        return _notice(db.execute("SELECT * FROM notifications WHERE id=?", (notice,)).fetchone())


@router.get("/admin/accounts")
def search_accounts(session: Current, q: str = ""):
    with session.transaction() as (db, learner):
        require_admin(db, learner)
        now = session.services.clock()
        query = q.strip()
        rows = db.execute(
            """SELECT id,username,display_name,is_admin,disabled,locked_until,qualification FROM accounts
                           WHERE instr(lower(username),lower(?))>0 OR instr(lower(display_name),lower(?))>0
                           ORDER BY created_at DESC,rowid DESC""",
            (query, query),
        )
        return {"items": [management_view(r, now) for r in rows]}


def _account(db: Connection, account: str) -> Row:
    row = db.execute(
        """SELECT id,learner_id,username,display_name,is_admin,disabled,locked_until,qualification
                       FROM accounts WHERE id=?""",
        (account,),
    ).fetchone()
    if not row:
        raise denied()
    return row


@router.post("/admin/accounts/{account}/status")
def status(account: str, data: Status, session: Current):
    with session.transaction(write=True) as (db, learner):
        admin = require_admin(db, learner)
        if admin["id"] == account:
            raise denied()
        previous = _account(db, account)
        now = session.services.clock()
        if bool(previous["disabled"]) != data.disabled:
            db.execute("UPDATE accounts SET disabled=? WHERE id=?", (data.disabled, account))
            if data.disabled:
                accounts.revoke(db, account, now)
                if session.services.revoke:
                    session.services.revoke(db, previous["learner_id"], now, None)
            notify(
                db,
                account,
                "账号已禁用" if data.disabled else "账号已恢复",
                "管理员已变更账号状态。如有疑问，请联系管理员核实。",
                now,
            )
            audit(
                db,
                learner,
                "ACCOUNT_STATUS",
                account,
                now,
                reason=data.reason,
                before={"disabled": bool(previous["disabled"])},
                after={"disabled": data.disabled},
            )
        return management_view(_account(db, account), now)


@router.post("/admin/accounts/{account}/reset-password")
def reset_password(account: str, data: passwords.Reset, session: Current):
    with session.transaction() as (db, learner):
        require_admin(db, learner)
        _account(db, account)
    digest = passwords.encode(data.password)
    with session.transaction(write=True) as (db, learner):
        require_admin(db, learner)
        now = session.services.clock()
        db.execute("UPDATE accounts SET password_digest=? WHERE id=?", (digest, account))
        accounts.revoke(db, account, now)
        notify(
            db, account, "登录密码已重置", "原有登录会话已失效。若非本人申请，请联系管理员核实。", now
        )
        audit(db, learner, "PASSWORD_RESET", account, now, reason=data.reason)
        return management_view(_account(db, account), now)


@router.get("/admin/audit")
def read_audit(
    session: Current, start: str | None = None, end: str | None = None, action: str | None = None
):
    with session.transaction() as (db, learner):
        require_admin(db, learner)
        try:
            left = parse_instant(start) if start is not None else -(2**63)
            right = parse_instant(end) if end is not None else 2**63 - 1
        except ApiError:
            raise ApiError(422, "INVALID_RANGE", "请使用含时区的查询时间。") from None
        if left >= right:
            raise ApiError(422, "INVALID_RANGE", "结束时间必须晚于开始时间。")
        rows = db.execute(
            """SELECT e.*,a.display_name FROM audit_events e JOIN accounts a ON a.id=e.actor_id
                           WHERE e.created_at>=? AND e.created_at<? AND (? IS NULL OR action=?)
                           ORDER BY e.created_at DESC,e.rowid DESC""",
            (left, right, action, action),
        )
        return {
            "items": [
                {
                    "id": r["id"],
                    "actorId": r["actor_id"],
                    "actorName": r["display_name"],
                    "target": r["target"],
                    "createdAt": timestamp(r["created_at"]),
                    "action": r["action"],
                    "reason": r["reason"],
                    "before": json.loads(r["before_json"]) if r["before_json"] else None,
                    "after": json.loads(r["after_json"]) if r["after_json"] else None,
                }
                for r in rows
            ]
        }
