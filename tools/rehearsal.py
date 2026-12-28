"""Create an independent, throwaway teaching cohort using the normal product actions."""

from __future__ import annotations

import argparse
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.classroom import (
    TOPIC,
    Account,
    ClassGroup,
    apply,
    classroom,
    create_course,
    get,
    import_bank,
    join,
    publish,
    receive,
    request,
)
from tools.classroom import catalog as make_catalog
from tools.make_handouts import ROOT, make_pdf

BEIJING = timezone(timedelta(hours=8))
FILE = "rehearsal.sqlite3"
PASS_LIST = "本次演示账号.txt"


@dataclass
class Timeline:
    """Synthetic dates are used only while the local example is created."""

    time: datetime

    def __call__(self):
        return int(self.time.timestamp() * 1000)

    def bootstrap(self, db: Path, admin: Account):
        from server.db import Database
        from server.identity import accounts, passwords
        from server.migrate import migrate

        if db.exists():
            raise FileExistsError("演练需要空白数据库。")
        store = Database(db)
        migrate(store)
        guest = passwords.Registration(**admin.login(), displayName=admin.display_name)
        digest = passwords.encode(guest.password)
        with store.transaction(write=True) as conn:
            accounts.create(conn, guest, digest, self(), admin=True)


def upload_notes(client, library_id: str, name: str, content: bytes):
    mime = "application/pdf" if name.endswith(".pdf") else "text/markdown"
    saved = request(
        client,
        "POST",
        f"/libraries/{library_id}/documents",
        201,
        files={"file": (name, content, mime)},
    )
    if saved["status"] != "READY":
        raise RuntimeError("合成讲义尚未完成索引。")


def submit(client, card, answer):
    return request(
        client,
        "POST",
        "/attempts/submit",
        json={"attemptId": card["attemptId"], "answer": answer},
    )


def personal(student):
    library = request(student, "POST", "/libraries", 201, json={"name": "操作系统读书笔记"})
    notes = (
        "# 调度前后的进程状态\n"
        "就绪进程已具备运行条件，等待调度器分配处理器。阻塞进程正在等待外部事件。\n"
        "时间片用完且仍可继续的进程会回到就绪队列；等待磁盘读取的进程进入阻塞状态。\n\n"
        "# 常见算法\n"
        "轮转调度按固定时间片为就绪进程依次提供运行机会。时间片过短会提高上下文切换开销。"
    )
    upload_notes(student, library["id"], "进程调度.md", notes.encode())
    upload_notes(
        student, library["id"], "英文阅读.pdf", make_pdf(8, "The scheduler selects a ready task.")
    )
    body = {
        "topic": "操作系统复习",
        "goal": "读懂进程状态转换，比较调度策略与内存管理方法。",
        "libraryIds": [library["id"]],
    }
    path = request(student, "POST", "/paths", 201, json=body)
    sections = [
        ("进程管理", [(TOPIC, "概念"), ("进程状态转换", "流程"), ("同步与互斥", "设计")]),
        ("内存管理", [("页表与地址转换", "流程"), ("页面置换", "概念")]),
        ("文件与存储", [("目录结构", "概念"), ("磁盘调度", "设计")]),
    ]
    modules = [
        {"title": title, "points": [{"name": name, "type": kind} for name, kind in points]}
        for title, points in sections
    ]
    tree = request(
        student,
        "PUT",
        "/paths/" + path["id"],
        json={**body, "modules": modules, "revision": path["revision"]},
    )
    questions = [
        (0, "时间片轮转的英文缩写是什么？", "RR", "由 Round Robin 两词的首字母组成。", "RR"),
        (
            1,
            "进程等待磁盘读操作完成时处于什么状态？用两个汉字回答。",
            "阻塞",
            "此时缺少外部事件，暂不能运行。",
            "就绪",
        ),
    ]
    for index, stem, key, explanation, answer in questions:
        card = request(
            student,
            "POST",
            f"/paths/{path['id']}/cards",
            201,
            json={
                "pointId": tree["modules"][0]["points"][index]["id"],
                "kind": "SHORT",
                "stem": stem,
                "correctAnswer": key,
                "explanation": explanation,
            },
        )
        submit(student, card, answer)
    return tree["id"]


def school(group: ClassGroup, timeline: Timeline, present: datetime):
    secondary = create_course(group.teacher, "操作系统 · 研讨小班")
    for student in group.students[:4]:
        join(student, secondary)
    make_catalog(group.teacher, secondary["id"])
    small = import_bank(group.teacher, secondary["id"])
    lib = request(
        group.teacher,
        "POST",
        f"/courses/{group.scope}/libraries",
        201,
        json={"name": "课堂资料"},
    )
    upload_notes(group.teacher, lib["id"], "第一讲.md", (ROOT / "fixtures/example.md").read_bytes())
    for course, versions, roster in (
        (group.scope, group.versions, group.students),
        (secondary["id"], small, group.students[:4]),
    ):
        diagnostic = publish(
            group.teacher,
            course,
            [versions["SINGLE"]],
            timeline.time,
            present - timedelta(days=1),
            title="第一讲 · 课前诊断",
        )
        for i, student in enumerate(roster):
            card = receive(student, diagnostic["id"], versions["SINGLE"])["card"]
            submit(student, card, "B" if i in (0, 1, 4, 5) else "A")
    from tools.demo_notebook import seed

    seed(group, timeline, present)
    timeline.time = present - timedelta(hours=18)
    exercise = publish(
        group.teacher,
        group.scope,
        [group.versions["SHORT"], group.versions["OPEN"]],
        timeline.time,
        present + timedelta(hours=4),
        title="调度策略与时间片",
    )
    timeline.time = present - timedelta(hours=2)
    for i, student in enumerate(group.students[1:]):
        card = receive(student, exercise["id"], group.versions["SHORT"])["card"]
        submit(student, card, "FCFS" if i % 2 == 0 else "RR")
    request(
        group.teacher,
        "POST",
        f"/assignments/{exercise['id']}/extend",
        json={"deadline": (present + timedelta(days=2)).isoformat()},
    )
    timeline.time = present - timedelta(minutes=25)
    personal(group.students[0])
    apply(group.students[-1])


def instructions(folder: Path, accounts: dict[str, Account]):
    text = [
        "MasteryPath 合成演练 · 仅用于本机临时课堂",
        "这些口令专属于本次新建的演练数据库。请勿上传、投屏此文件或带入正式环境。",
        "请使用多个独立浏览器配置文件（Profile）或不同浏览器区分角色；同一浏览器的普通标签及多个隐身窗口会共享登录身份。",
        "",
        "学习者 01 有个人地图、待复习项和未提交的作业。学习者 06 已提交一份待审申请。",
        "教师可在两个班查看目录、题库及作业。助教只在主班维护目录和题库。",
        "错题本 · 学习者 01 已修正错因并答对一次同类题，下一次进入第 2 轮。",
        "学习报告 · 选择操作系统原理可见个人复习历史，教师可对照六人班和四人研讨班。",
        "",
        "身份  ·  账号  ·  本机演练口令",
    ]
    text.extend(
        f"{item.display_name}  ·  {item.username}  ·  {item.password}" for item in accounts.values()
    )
    with os.fdopen(
        os.open(folder / PASS_LIST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
    ) as handle:
        handle.write("\n".join(text) + "\n")


def generate(folder: Path, present: datetime) -> tuple[Path, dict[str, Account]]:
    folder.mkdir(parents=False, exist_ok=False, mode=0o700)
    db = folder / FILE
    clock = Timeline(present - timedelta(days=2))
    with classroom(db, clock=clock, size=6, bootstrap=clock.bootstrap) as group:
        school(group, clock, present)
        clock.time = present
        assert len(get(group.teacher, "/courses")["items"]) == 2
        assert any(r["scopeKind"] == "PATH" for r in get(group.students[0], "/reviews")["items"])
    with sqlite3.connect(db) as conn:
        # Seeding cookies never serve as a login shortcut.
        conn.execute("DELETE FROM account_sessions")
        conn.execute("DELETE FROM sessions")
        if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute(
            "PRAGMA integrity_check"
        ).fetchone() != ("ok",):
            raise RuntimeError("演练数据校验失败。")
    return db, group.accounts


def prepare(folder: Path, present: datetime) -> Path:
    db, accounts = generate(folder, present)
    instructions(folder, accounts)
    return db


def create_sample() -> Path:
    # This entry point runs in a separate process. Never inherit a developer's provider or key.
    for name in tuple(os.environ):
        if name.startswith("MP_"):
            os.environ.pop(name)
    os.environ["MP_REMOTE_ENABLED"] = "0"
    parent = ROOT / ".local/demos"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = datetime.now(BEIJING).replace(microsecond=0)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".creating-") as staging:
        folder = Path(staging) / "class"
        database = prepare(folder, now)
        ready = parent / (now.strftime("%Y%m%d-%H%M%S-") + Path(staging).name[-8:])
        folder.rename(ready)
        return ready / database.name


def main():
    parser = argparse.ArgumentParser(description="新建独立演练班，原个人空间和旧演练数据保留。")
    parser.parse_args()
    db = create_sample()
    print(db)


if __name__ == "__main__":
    main()
