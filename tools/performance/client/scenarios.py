"""V3.3 表 4-1。只在本次新建的临时库中准备输入，计时期间使用系统时钟。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Connection
from time import time_ns

PLANS = {
    "p1": {"p1": 30, "warmup": 5, "online": 0, "concurrent": 0, "rounds": 0},
    "pilot": {"p1": 0, "warmup": 5, "online": 100, "concurrent": 10, "rounds": 10},
    "scale": {"p1": 0, "warmup": 5, "online": 300, "concurrent": 30, "rounds": 10},
    "smoke": {"p1": 1, "warmup": 1, "online": 3, "concurrent": 2, "rounds": 1},
}


def prepare(db: Path, plan: dict) -> dict:
    from fastapi.testclient import TestClient

    from server.main import create_app
    from tools.classroom import Account, classroom, new_user, publish, request
    from tools.rehearsal import Timeline

    if db.exists():
        raise FileExistsError("需要独立的新库。")
    now = datetime.now(UTC)
    earlier = Timeline(now - timedelta(minutes=30))
    data = {}
    if plan["rounds"]:
        # 仅准备班级和独立作业。学生在浏览器驱动中依次注册、入班，避免为闲置人群开页面。
        with classroom(db, size=0, clock=earlier, bootstrap=earlier.bootstrap) as group:
            jobs = [
                publish(
                    group.teacher,
                    group.scope,
                    [group.versions["SHORT"]],
                    earlier.time,
                    now + timedelta(hours=8),
                    hint=True,
                    title=f"提交判分 {i + 1:02d}",
                )["id"]
                for i in range(plan["warmup"] + plan["rounds"])
            ]
            data.update(course=group.scope, code=group.course["inviteCode"], jobs=jobs)
            for person in (group.administrator, group.teacher, group.assistant):
                request(person, "POST", "/auth/logout")

    if plan["p1"]:
        account = Account("perf-map", "地图测试学习者")
        with TestClient(create_app(db, clock=earlier), base_url="https://testserver") as student:
            new_user(student, account)
            body = {"topic": "操作系统", "goal": "比较调度算法", "libraryIds": []}
            path = request(student, "POST", "/paths", 201, json=body)
            scope = path["id"]
            module = {"title": "进程管理", "points": [{"name": "进程调度", "type": "概念"}]}
            tree = request(
                student,
                "PUT",
                "/paths/" + scope,
                json={**body, "revision": path["revision"], "modules": [module]},
            )
            point = tree["modules"][0]["points"][0]["id"]
            for stem, key in (("先来先服务的英文缩写？", "FCFS"), ("时间片轮转的英文缩写？", "RR")):
                card = request(
                    student,
                    "POST",
                    f"/paths/{scope}/cards",
                    201,
                    json={"pointId": point, "kind": "SHORT", "stem": stem, "correctAnswer": key},
                )
                if key == "FCFS":
                    request(
                        student,
                        "POST",
                        "/attempts/submit",
                        json={"attemptId": card["attemptId"], "answer": "RR"},
                    )
            request(student, "POST", "/auth/logout")
            data.update(login=account.login(), path=scope, point=point)
    return data


def verify_database(db: Connection, plan: dict, jobs: list[str]) -> dict:
    """按人和作业核验一次签发、一次保存、一次开轮，另查闲置会话与最终排期。"""
    online = db.execute(
        """SELECT COUNT(DISTINCT a.id) FROM account_sessions s JOIN accounts a ON a.id=s.account_id
           WHERE s.revoked_at IS NULL AND s.expires_at>? AND NOT a.disabled""",
        (time_ns() // 1_000_000,),
    ).fetchone()[0]
    rows = db.execute(
        """SELECT t.assignment_id, a.username, b.answer, b.result, r.id IS NOT NULL
           FROM attempts t JOIN accounts a ON a.learner_id=t.learner_id
           LEFT JOIN answers b ON b.attempt_id=t.id
           LEFT JOIN review_rounds r ON r.opened_by=t.id WHERE t.source='ASSIGNMENT'"""
    ).fetchall()
    expected = set()
    rounds = []
    for i, job in enumerate(jobs):
        for student in range(1, plan["concurrent"] + 1):
            correct = (student + i) % 2 == 0
            expected.add(
                (
                    job,
                    f"perf-{student}",
                    "FCFS" if correct else "RR",
                    "correct" if correct else "incorrect",
                    1,
                )
            )
        batch = [row for row in rows if row[0] == job]
        rounds.append(
            {
                "phase": "warmup" if i < plan["warmup"] else "measured",
                "issued": len(batch),
                "saved": sum(row[3] is not None for row in batch),
                "checked": sum(tuple(row) in expected for row in batch),
            }
        )
    scheduled = db.execute(
        """SELECT COUNT(*) FROM progress p JOIN attempts t ON t.id=p.last_attempt_id
           JOIN answers b ON b.attempt_id=t.id JOIN review_rounds r ON r.opened_by=t.id
           WHERE t.assignment_id=? AND r.status='SCHEDULED' AND r.due_at=b.due_at
             AND p.mastery=b.mastery AND p.last_saved_at=b.saved_at""",
        (jobs[-1],),
    ).fetchone()[0]
    return {
        "online": online,
        "rounds": rounds,
        "latestSchedules": scheduled,
        "ok": online == plan["online"]
        and len(jobs) == plan["warmup"] + plan["rounds"] == len(set(jobs))
        and len(rows) == len(expected)
        and {tuple(row) for row in rows} == expected
        and scheduled == plan["concurrent"],
    }
