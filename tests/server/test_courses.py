"""本班身份、邀请码的提交重验、重复加入和撤销后的历史保留。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from server.context import timestamp
from server.courses import require_course

from .test_identity import API, call, register


@pytest.fixture
def teacher(client):
    _, who = register(client, "teacher-a")
    # 单独验证建课端的资格门槛。申请与审批集成另测。
    assert (
        call(client, "/courses", 403, json={"name": "系统", "term": "秋季"})["code"]
        == "QUALIFICATION_REQUIRED"
    )
    with client.app.state.services.database.transaction(write=True) as db:
        db.execute("UPDATE accounts SET qualification='APPROVED' WHERE id=?", (who["account"]["id"],))
    return client


def create(teacher, **kw):
    return call(teacher, "/courses", 201, json={"name": "系统", "term": "秋季"} | kw)


def join(student, course, expected=200):
    return call(
        student, "/courses/join", expected, json={"code": course["inviteCode"], "courseId": course["id"]}
    )


def grant(teacher, course, username, grant=True, status=200):
    return call(
        teacher,
        f"/courses/{course['id']}/assistants",
        status,
        json={"username": username, "grant": grant},
    )


def test_course_list_batches_reads_without_mixing_roles_or_invites(teacher, factory, clock, monkeypatch):
    store = teacher.app.state.services.database
    connection = store.connection
    reads = 0

    def count_select(sql):
        nonlocal reads
        if sql.lstrip().upper().startswith("SELECT"):
            reads += 1

    @contextmanager
    def traced(**options):
        with connection(**options) as db:
            db.set_trace_callback(count_select)
            yield db

    def listing():
        nonlocal reads
        reads = 0
        items = teacher.get(API + "/courses").json()["items"]
        return items, reads

    monkeypatch.setattr(store, "connection", traced)
    courses = [create(teacher, inviteExpiresAt=timestamp(clock.now + 60000))]
    items, one_course = listing()
    assert items == courses
    courses.extend(create(teacher) for _ in range(7))
    with TestClient(factory()) as other:
        register(other, "course-reader")
        student = join(other, courses[0])
        grant(teacher, courses[1], "course-reader")
        visible = other.get(API + "/courses").json()["items"]
        assert visible == [other.get(f"{API}/courses/{courses[1]['id']}").json(), student]
        assert [item["role"] for item in visible] == ["ASSISTANT", "STUDENT"]
        assert all("inviteCode" not in item and "inviteExpiresAt" not in item for item in visible)
    courses[0] = call(teacher, f"/courses/{courses[0]['id']}/invite")
    items, eight_courses = listing()
    assert items == list(reversed(courses))
    assert eight_courses == one_course
    with store.transaction(write=True) as db:
        db.execute("UPDATE accounts SET qualification='NONE' WHERE username='teacher-a'")
    assert teacher.get(API + "/courses").status_code == 403


def test_preview_code_reset_exact_expiry_and_repeated_join(teacher, factory, clock, monkeypatch):
    from server.courses import routes

    values = iter([7, 7, 89, 301])
    monkeypatch.setattr(routes.secrets, "randbelow", lambda n: next(values))
    course = create(teacher)
    assert course["inviteCode"] == "000007" and course["role"] == "TEACHER"
    base = f"/courses/{course['id']}"
    with TestClient(factory()) as c:
        assert c.get(API + "/courses").status_code == 401
        register(c, "student-a")
        preview = call(c, "/courses/preview", json={"code": "000007"})
        assert not preview["joined"] and preview["id"] == course["id"]
        assert c.get(API + base).status_code == 403
        rotated = call(teacher, base + "/invite", json={"inviteExpiresAt": timestamp(clock.now + 100)})
        assert rotated["inviteCode"] == "000089"
        assert join(c, course, 409)["code"] == "INVALID_INVITE"
        clock.now += 100
        assert join(c, rotated, 409)["code"] == "INVALID_INVITE"
        assert (
            call(teacher, base + "/invite", 422, json={"inviteExpiresAt": timestamp(clock.now)})["code"]
            == "INVALID_EXPIRY"
        )
        current = call(teacher, base + "/invite")
        assert current["inviteCode"] == "000301"
        assert (
            call(c, "/courses/join", 409, json={"code": "000301", "courseId": "other"})["code"]
            == "INVITE_CHANGED"
        )
        joined = join(c, current)
        assert joined["role"] == "STUDENT" and "inviteCode" not in joined
        assert join(c, current) == joined and joined["studentCount"] == 1
        assert call(c, "/courses/preview", json={"code": "000301"})["joined"]
        assert c.get(API + base + "/members").status_code == 403
        assert c.post(API + base + "/invite").status_code == 403
        assert teacher.get(API + base).json()["studentCount"] == 1
        assert call(c, base + "/leave", 422, json={"confirm": False})["code"] == "CONFIRM_REQUIRED"
        call(c, base + "/leave", 204, json={"confirm": True})
        assert c.get(API + base).status_code == 403
        with c.app.state.services.database.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM course_members").fetchone()[0] == 1
            assert [
                r[0] for r in db.execute("SELECT new_role FROM membership_history ORDER BY sequence")
            ] == ["TEACHER", "STUDENT", None]


def test_roles_separate_and_assistant_reverts_prior_membership(teacher, factory):
    a, b = create(teacher), create(teacher)
    with TestClient(factory()) as agent:
        _, who = register(agent, "assistant")
        join(agent, a)
        join(agent, b)
        grant(teacher, a, "teacher-a", status=422)
        grant(teacher, a, "no-user", status=422)
        before = teacher.get(f"{API}/courses/{a['id']}/members").json()
        assigned = grant(teacher, a, "assistant")
        assert grant(teacher, a, "assistant") == assigned
        assert [m["role"] for m in assigned["items"]] == ["TEACHER", "ASSISTANT"]
        assert agent.get(f"{API}/courses/{a['id']}").json()["role"] == "ASSISTANT"
        assert agent.get(f"{API}/courses/{b['id']}").json()["role"] == "STUDENT"
        grant(agent, a, "teacher-a", status=403)
        assert agent.get(f"{API}/courses/{a['id']}/members").status_code == 403
        with agent.app.state.services.database.transaction() as db:
            assert require_course(db, who["learnerId"], a["id"], roles=("ASSISTANT",)) == "ASSISTANT"
        assert grant(teacher, a, "assistant", False) == before
        call(agent, f"/courses/{a['id']}/leave", 204, json={"confirm": True})
        grant(teacher, a, "assistant")
        grant(teacher, a, "assistant", False)
        assert agent.get(f"{API}/courses/{a['id']}").status_code == 403
        assert agent.get(f"{API}/courses/{b['id']}").json()["role"] == "STUDENT"


def test_concurrent_join_and_audit_rollback(teacher, factory):
    course = create(teacher)
    with TestClient(factory()) as c:
        register(c, "student-2")
        store = c.app.state.services.database
        with store.transaction(write=True) as db:
            db.execute("""CREATE TRIGGER block_audit AFTER INSERT ON audit_events
                          WHEN NEW.action='COURSE_JOINED' BEGIN SELECT RAISE(ABORT,'fault'); END""")
        assert join(c, course, 503)["code"] == "STORAGE_UNAVAILABLE"
        with store.transaction(write=True) as db:
            assert db.execute("SELECT count(*) FROM course_members").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM membership_history").fetchone()[0] == 1
            db.execute("DROP TRIGGER block_audit")
        start = Barrier(10)

        def submit(_):
            start.wait(timeout=15)
            return join(c, course)

        with ThreadPoolExecutor(max_workers=10) as pool:
            rows = list(pool.map(submit, range(10)))
        assert all(row == rows[0] and row["studentCount"] == 1 for row in rows)
        with store.transaction() as db:
            assert db.execute("SELECT count(*) FROM membership_history").fetchone()[0] == 2
            assert (
                db.execute("SELECT count(*) FROM audit_events WHERE action='COURSE_JOINED'").fetchone()[
                    0
                ]
                == 1
            )
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
