"""独立装配课程路由和真实会话、授权、排期与教练迁移，账号与班级均为合成输入。"""

from contextlib import contextmanager
from secrets import token_urlsafe

from fastapi import FastAPI
from fastapi.testclient import TestClient

from learning.coach import deactivate as stop_coach
from learning.course import catalog
from learning.library import create_engine
from learning.providers.embedding import LocalEncoder
from server.context import COOKIE_NAME, Services, session_hash
from server.db import Database
from server.http import ApiBoundary, install_error_handlers
from server.migrate import migrate
from server.review.schedule import deactivate as cancel_schedule

BASE = "/api/v1/courses/c1"
OTHER = "/api/v1/courses/c2"
POINT = {"name": "进程调度", "type": "概念"}


def structure(*points):
    return {
        "revision": 0,
        "chapters": [{"title": "操作系统", "sections": [{"title": "进程", "points": list(points)}]}],
    }


def first_point(view):
    return view["chapters"][0]["sections"][0]["points"][0]


def deactivate(db, scope, point, now):
    cancel_schedule(db, scope, point, now)
    stop_coach(db, scope, point, now)


class Lab:
    now = 1_798_628_400_000

    def __init__(self, path):
        self.store = Database(path)
        migrate(self.store)
        self.sessions = {}
        with self.store.transaction(write=True) as db:
            for name in ("teacher", "assistant", "student", "admin", "second"):
                db.execute("INSERT INTO learners VALUES (?,1)", (name,))
                db.execute(
                    """INSERT INTO accounts(id,learner_id,username,display_name,is_admin,qualification,created_at)
                       VALUES (?,?,?,?,?,?,1)""",
                    (
                        name,
                        name,
                        name,
                        name,
                        int(name == "admin"),
                        "APPROVED" if name in ("teacher", "second") else "NONE",
                    ),
                )
                self.sessions[name] = token_urlsafe(24)
                db.execute(
                    "INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at) VALUES (?,?,1,?)",
                    (session_hash(self.sessions[name]), name, self.now + 86_400_000),
                )
            for course, teacher in (("c1", "teacher"), ("c2", "second")):
                db.execute("INSERT INTO scopes VALUES (?,'COURSE')", (course,))
                db.execute(
                    "INSERT INTO courses(id,name,term,teacher_id,created_at) VALUES (?,'系统','秋季',?,1)",
                    (course, teacher),
                )
                db.execute("INSERT INTO course_members VALUES (?,?,'TEACHER',1)", (course, teacher))
            db.executemany(
                "INSERT INTO course_members VALUES (?,?,?,1)",
                [
                    ("c1", "assistant", "ASSISTANT"),
                    ("c1", "student", "STUDENT"),
                    ("c2", "assistant", "STUDENT"),
                ],
            )

    def as_user(self, name):
        self.client.cookies.set(COOKIE_NAME, self.sessions[name])
        return self.client

    def seed(self, *points, base=BASE):
        response = self.client.put(base + "/catalog", json=structure(*(points or [POINT])))
        assert response.status_code == 200, response.text
        return response.json()


@contextmanager
def course_app(tmp_path, *routers):
    lab = Lab(tmp_path / "course.sqlite3")
    app = FastAPI()
    app.add_middleware(ApiBoundary)
    install_error_handlers(app)
    app.state.services = Services(
        lab.store, create_engine(encoder=LocalEncoder()), lambda: lab.now, on_deactivate=deactivate
    )
    for router in (catalog.router, *routers):
        app.include_router(router, prefix="/api/v1")
    with TestClient(app) as client:
        lab.client = client
        lab.as_user("teacher")
        yield lab
