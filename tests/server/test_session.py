from secrets import token_urlsafe

from fastapi.testclient import TestClient

from server.context import COOKIE_NAME, COOKIE_SECONDS


def test_session_is_persistent_and_cannot_be_chosen(factory, clock):
    with TestClient(factory(), base_url="https://testserver") as browser:
        response = browser.get("/api/v1/session")
        assert response.status_code == 200
        assert set(response.json()) == {"learnerId"}
        assert "no-store" in response.headers["Cache-Control"]
        cookie = response.headers["set-cookie"]
        assert all(k in cookie for k in ("HttpOnly", "Secure", "SameSite=strict", "Max-Age"))
        assert "set-cookie" not in browser.get("/api/v1/session").headers
        old = browser.cookies.get(COOKIE_NAME)
    with TestClient(factory(), base_url="https://testserver") as restarted:
        restarted.cookies.set(COOKIE_NAME, old, domain="testserver.local")
        assert restarted.get("/api/v1/session").json() == response.json()
        clock.now += COOKIE_SECONDS * 1000
        assert restarted.get("/api/v1/session").json() != response.json()
        restarted.cookies.clear()
        restarted.cookies.set(COOKIE_NAME, response.json()["learnerId"])
        assert restarted.get("/api/v1/session").json() != response.json()


def test_origin_and_static_assets(factory, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<main>学习空间</main>")
    (dist / "assets/app.js").write_text("export default 1;")
    with TestClient(factory(web_dist=dist)) as browser:
        assert browser.get("/").text == "<main>学习空间</main>"
        assert browser.get("/assets/app.js").status_code == 200
        assert browser.get("/api/v1/health").json() == {"status": "ok"}
        for headers in [
            {"Origin": "http://other.example"},
            {"Origin": "null"},
            {"Origin": "https://testserver"},
            {"Sec-Fetch-Site": "cross-site"},
        ]:
            result = browser.get("/api/v1/session", headers=headers)
            assert result.status_code == 403
            assert result.json()["code"] == "ORIGIN_DENIED"
            assert "set-cookie" not in result.headers
        assert browser.get("/api/v1/session", headers={"Origin": "http://testserver"}).status_code == 200
        assert browser.get("/api/v1/session", headers={"Host": "other.example"}).status_code == 400


def test_no_identity_or_guest_loss_when_session_insert_is_ignored(factory):
    with TestClient(factory()) as browser:
        db = browser.app.state.services.database
        old = browser.get("/api/v1/session").json()
        with db.transaction(write=True) as conn:
            conn.execute(
                "CREATE TRIGGER ignore_issuance BEFORE INSERT ON account_sessions "
                "BEGIN SELECT RAISE(IGNORE); END"
            )
        attempt = browser.post(
            "/api/v1/auth/register",
            json={
                "username": "synthetic-learner",
                "password": token_urlsafe(18) + "rX8.",
                "displayName": "合成学生",
            },
        )
        assert attempt.status_code == 503 and "set-cookie" not in attempt.headers
        assert browser.get("/api/v1/session").json() == old
        with db.transaction() as conn:
            assert conn.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0
            assert conn.execute("SELECT count(*) FROM account_sessions").fetchone()[0] == 0
