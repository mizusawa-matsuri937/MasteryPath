"""Synthetic teaching scenario shared by integration tests and the local rehearsal.

All identities are created using normal account and course actions. The only
privileged bootstrap is the same local administrator command used at deployment.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from server.main import create_app
from tools.make_handouts import ROOT, make_pdf

API = "/api/v1"
TEMPLATE = ROOT / "fixtures/m3/question-bank-template.xlsx"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TITLE = "操作系统原理"
TOPIC = "进程调度"


@dataclass(frozen=True)
class Account:
    username: str
    display_name: str
    password: str = field(default_factory=lambda: secrets.token_urlsafe(18) + "xR7!", repr=False)

    def login(self):
        return {"username": self.username, "password": self.password}


def create_admin(db: Path, account: Account) -> None:
    if db.exists():
        raise FileExistsError("合成数据必须在新库初始化，不可复用现有账号库。")
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "server.identity.admin",
            "create",
            "--username",
            account.username,
            "--display-name",
            account.display_name,
            "--password-stdin",
        ],
        cwd=ROOT,
        env={**env, "MP_DB": str(db.resolve()), "MP_REMOTE_ENABLED": "0"},
        input=account.password + "\n",
        capture_output=True,
        timeout=30,
        check=False,
        text=True,
    )
    if result.returncode or not db.is_file():
        raise RuntimeError(f"无法初始化本次演练的独立管理员，退出码 {result.returncode}。")


def request(client, method: str, path: str, expected: int = 200, **kwargs):
    response = client.request(method, API + path, **kwargs)
    if response.status_code != expected:
        # Never include request/response bodies or cookies in assertion errors.
        detail = "HTTP"
        if response.headers.get("content-type", "").startswith("application/json"):
            data = response.json()
            if isinstance(data, dict):
                detail = data.get("code", detail)
        raise AssertionError(
            f"{method} {path} 应为 {expected}，实际为 {response.status_code} ({detail})"
        )
    return response.json() if response.content else None


def get(client, path: str):
    return request(client, "GET", path)


def new_user(client, account: Account):
    get(client, "/session")
    return request(
        client,
        "POST",
        "/auth/register",
        201,
        json={**account.login(), "displayName": account.display_name},
    )


def login(client, account: Account):
    get(client, "/session")
    return request(client, "POST", "/auth/login", json=account.login())


def apply(teacher):
    proof = make_pdf(1, "Synthetic teaching assignment - operating systems - classroom demo only")
    return request(
        teacher,
        "POST",
        "/teacher-applications",
        201,
        files={"proof": ("teaching-demo.pdf", proof, "application/pdf")},
        data={"statement": "合成任课证明，仅用于教学演练。"},
    )


def decide(admin, application_id: str, approved: bool):
    return request(
        admin,
        "POST",
        f"/admin/teacher-applications/{application_id}/decision",
        json={
            "decision": "APPROVED" if approved else "REJECTED",
            "reason": "已核对合成任课证明" if approved else "合成场景检查补件流程",
        },
    )


def create_course(teacher, name: str = TITLE):
    return request(
        teacher,
        "POST",
        "/courses",
        201,
        json={"name": name, "term": "2026–2027 学年 第一学期"},
    )


def join(student, course: dict):
    code, course_id = course["inviteCode"], course["id"]
    preview = request(student, "POST", "/courses/preview", json={"code": code})
    assert preview["id"] == course_id
    return request(student, "POST", "/courses/join", json={"code": code, "courseId": course_id})


def catalog(teacher, course_id: str):
    points = [
        {"name": TOPIC, "type": "概念"},
        {"name": "进程状态转换", "type": "流程"},
        {"name": "死锁预防", "type": "设计"},
    ]
    return request(
        teacher,
        "PUT",
        f"/courses/{course_id}/catalog",
        json={
            "revision": 0,
            "chapters": [
                {
                    "title": "进程管理",
                    "sections": [
                        {"title": "调度与状态", "points": points[:2]},
                        {"title": "同步与互斥", "points": points[2:]},
                    ],
                }
            ],
        },
    )


def preview_bank(teacher, scope: str, workbook: bytes):
    return request(
        teacher,
        "POST",
        f"/courses/{scope}/bank/preview",
        files={"file": ("bank.xlsx", workbook, XLSX)},
    )


def import_bank(teacher, scope: str):
    result = preview_bank(teacher, scope, TEMPLATE.read_bytes())
    assert result["valid"] and len(result["items"]) == 3 and not result["errors"]
    confirmed = request(
        teacher,
        "POST",
        f"/courses/{scope}/bank/confirm",
        201,
        json={"previewId": result["previewId"]},
    )
    assert len(confirmed["items"]) == 3
    return {row["kind"]: row["cardVersion"] for row in confirmed["items"]}


def publish(
    teacher,
    scope: str,
    versions: list[str],
    start: datetime,
    deadline: datetime,
    *,
    hint: bool | None = None,
    title: str = "从就绪队列到运行",
):
    body = {
        "title": title,
        "startsAt": start.isoformat(),
        "deadline": deadline.isoformat(),
        "cardVersions": versions,
    }
    if hint is not None:
        body["hintMode"] = hint
    return request(teacher, "POST", f"/courses/{scope}/assignments", 201, json=body)


def receive(student, assignment: str, version: str):
    return request(
        student,
        "POST",
        f"/assignments/{assignment}/attempts",
        201,
        json={"cardVersion": version},
    )


@dataclass
class ClassGroup:
    teacher: TestClient
    administrator: TestClient
    assistant: TestClient
    students: list[TestClient]
    accounts: dict[str, Account]
    course: dict
    point_id: str
    versions: dict[str, str]

    @property
    def scope(self):
        return self.course["id"]


@contextmanager
def classroom(db: Path, *, clock=None, size=2, bootstrap=create_admin):
    accounts = {
        "admin": Account("demo-admin", "教学管理员"),
        "teacher": Account("demo-teacher", "任课教师"),
        "assistant": Account("demo-assistant", "课程助教"),
    }
    for i in range(size):
        accounts[f"student{i + 1}"] = Account(f"demo-student-{i + 1}", f"学习者 {i + 1:02d}")
    bootstrap(db, accounts["admin"])
    with ExitStack() as resources:
        browsers = {}
        for role, account in accounts.items():
            client = resources.enter_context(
                TestClient(create_app(db, clock=clock), base_url="https://testserver")
            )
            if role == "admin":
                login(client, account)
            else:
                new_user(client, account)
            browsers[role] = client
        admin, teacher = browsers["admin"], browsers["teacher"]
        application = apply(teacher)
        decide(admin, application["id"], True)
        assert get(teacher, "/auth/me")["qualification"] == "APPROVED"
        course = create_course(teacher)
        students = [browsers[f"student{i + 1}"] for i in range(size)]
        for student in students:
            join(student, course)
        assistant = browsers["assistant"]
        scope = course["id"]
        request(
            teacher,
            "POST",
            f"/courses/{scope}/assistants",
            json={"username": accounts["assistant"].username, "grant": True},
        )
        tree = catalog(assistant, scope)
        point = tree["chapters"][0]["sections"][0]["points"][0]
        assert point["name"] == TOPIC
        versions = import_bank(assistant, scope)
        yield ClassGroup(teacher, admin, assistant, students, accounts, course, point["id"], versions)
