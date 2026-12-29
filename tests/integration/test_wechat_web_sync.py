"""本地 HTTP 联调。模拟开发工具的 HTTPS 请求头，不调用微信或真机。"""

from datetime import timedelta

from fastapi.testclient import TestClient

from server.main import create_app
from tools.classroom import Account, get, login, new_user, request

from .test_personal import EVENING, Clock, build_path, count_rows, due, same_time, self_card, submit


def test_ide_submission_survives_web_replay_and_fresh_login(tmp_path, monkeypatch):
    db = tmp_path / "shared.sqlite3"
    clock = Clock(EVENING)
    app_id = "wx" + "1" * 16
    monkeypatch.setenv("MP_REMOTE_ENABLED", "0")
    monkeypatch.setenv("MP_WECHAT_APP_ID", app_id)
    learner = Account("student-sync", "联调学员")
    app = create_app(db, clock=clock)
    with (
        TestClient(app, base_url="https://testserver") as web,
        TestClient(app, base_url="https://testserver") as mini,
    ):
        owner = new_user(web, learner)["learnerId"]
        scope, point = build_path(web)
        attempt = self_card(web, scope, point)

        mini.headers.update(
            {
                "Sec-Fetch-Site": "cross-site",
                "Sec-Fetch-Mode": "cors",
                "X-MP-Client": "miniprogram",
                "User-Agent": "MicroMessenger wechatdevtools/2.0",
                "Referer": f"https://servicewechat.com/{app_id}/devtools/page-frame.html",
            }
        )
        guest = get(mini, "/session")["learnerId"]
        assert guest != owner
        mini.headers["X-MP-Learner"] = guest
        assert request(mini, "POST", "/auth/login", json=learner.login())["learnerId"] == owner
        mini.headers["X-MP-Learner"] = owner
        assert get(mini, f"/attempts/{attempt}")["card"]["pointId"] == point
        saved = submit(mini, attempt, "FCFS")
        assert saved["result"] == "incorrect"
        same_time(saved["dueAt"], EVENING + timedelta(minutes=10))
        assert submit(web, attempt, "FCFS") == saved
        assert count_rows(db) == (1, 1, 1)

    app = create_app(db, clock=clock)
    with (
        TestClient(app, base_url="https://testserver") as fresh,
        TestClient(app, base_url="https://testserver") as other,
    ):
        assert login(fresh, learner)["learnerId"] == owner
        assert get(fresh, f"/attempts/{attempt}")["feedback"] == saved
        assert due(fresh) == []
        clock.time = EVENING + timedelta(minutes=10)
        (task,) = due(fresh)
        assert task["pointId"] == point and task["dueAt"] == saved["dueAt"]
        new_user(other, Account("student-other", "另一名学员"))
        assert request(other, "GET", f"/attempts/{attempt}", 403)["code"] == "ACCESS_DENIED"
        assert due(other) == []
