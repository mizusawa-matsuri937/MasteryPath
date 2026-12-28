"""用真实作业、判分、排期与教练验证课程目录停用的事务边界。"""

from copy import deepcopy

from learning import coach
from learning.course import assignments, bank
from server.assessment import routes
from server.context import timestamp
from tests.learning.course.test_catalog_lab import BASE, POINT, course_app, first_point

CATALOG = BASE + "/catalog"


def publish(lab, point, start, end):
    card = lab.client.post(
        BASE + "/bank",
        json={"kind": "SHORT", "stem": "请写出缩写。", "correctAnswer": "FCFS", "pointId": point},
    )
    assert card.status_code == 201
    version = card.json()["cardVersion"]
    response = lab.client.post(
        BASE + "/assignments",
        json={
            "title": "调度作业",
            "startsAt": timestamp(start),
            "deadline": timestamp(end),
            "cardVersions": [version],
        },
    )
    assert response.status_code == 201
    return "/api/v1/assignments/" + response.json()["id"], version


def test_assigned_point_cannot_stop_until_latest_deadline_and_rollback_includes_previous_point(tmp_path):
    with course_app(tmp_path, bank.router, assignments.router, routes.router, coach.router) as lab:
        saved = lab.seed(POINT, {"name": "任务调度", "type": "流程"})
        one, two = saved["chapters"][0]["sections"][0]["points"]
        now = lab.now
        task, old = publish(lab, one["id"], now, now + 1000)
        later, _ = publish(lab, two["id"], now + 5000, now + 10000)
        # 新题版不改变已发布作业的题面与判分依据。
        update = lab.client.put(
            BASE + "/bank/" + old,
            json={"kind": "SHORT", "stem": "新题", "correctAnswer": "SJF", "pointId": one["id"]},
        )
        assert update.status_code == 200
        student = lab.as_user("student")
        card = student.post(task + "/attempts", json={"cardVersion": old}).json()["card"]
        assert card["stem"] == "请写出缩写。" and "correctAnswer" not in card
        result = student.post(
            "/api/v1/attempts/submit", json={"attemptId": card["attemptId"], "answer": "SJF"}
        )
        assert result.json()["result"] == "incorrect" and "correctAnswer" not in result.json()
        state = first_point(student.get(CATALOG).json())
        assert state["mastery"] == 0 and state["roundId"] and state["dueAt"] == timestamp(now + 600_000)
        assert first_point(lab.as_user("assistant").get(CATALOG).json())["mastery"] is None
        lab.now = now + 1000
        run = lab.as_user("student").post(
            "/api/v1/coach/runs", json={"scopeId": "c1", "pointId": one["id"]}
        )
        assert run.json()["status"] == "RUNNING"
        teacher = lab.as_user("teacher")
        assert first_point(teacher.get(CATALOG).json())["roundId"] is None
        draft = deepcopy(saved)
        draft["chapters"][0]["title"] = "排期与目录"
        for point in draft["chapters"][0]["sections"][0]["points"]:
            point["active"] = False
        # 第一个点已过期且可停用，第二个点的作业尚未开始，整个事务必须回滚。
        failure = teacher.put(CATALOG, json=draft)
        assert failure.status_code == 409 and failure.json()["code"] == "POINT_IN_USE"
        assert teacher.get(CATALOG).json() == saved
        with lab.store.transaction() as db:
            assert db.execute("SELECT status FROM review_rounds").fetchone()[0] == "SCHEDULED"
            assert db.execute("SELECT status FROM coach_runs").fetchone()[0] == "RUNNING"

        latest = now + 650_000
        assert teacher.post(later + "/extend", json={"deadline": timestamp(latest)}).status_code == 200
        lab.now = now + 10000
        assert teacher.put(CATALOG, json=draft).status_code == 409
        lab.now = latest
        updated = teacher.put(CATALOG, json=draft)
        assert updated.status_code == 200 and updated.json()["revision"] == 2
        assert all(not row["active"] for row in teacher.get(BASE + "/bank").json()["items"])
        with lab.store.transaction() as db:
            row = db.execute("SELECT * FROM review_rounds").fetchone()
            assert row["status"] == "CANCELLED" and row["first_due_at"] == now + 600_000
            assert row["closed_at"] == latest
            assert db.execute("SELECT reason FROM coach_runs").fetchone()[0] == "POINT_INACTIVE"
            assert db.execute("SELECT count(*) FROM answers").fetchone()[0] == 1
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        student = lab.as_user("student")
        point = first_point(student.get(CATALOG).json())
        assert point["id"] == one["id"] and not point["active"]
        assert point["mastery"] == 0 and point["dueAt"] is None and point["roundId"] is None
        attempt = student.get("/api/v1/attempts/" + card["attemptId"]).json()
        assert attempt["card"]["cardVersion"] == old and attempt["feedback"]["correctAnswer"] == "FCFS"
