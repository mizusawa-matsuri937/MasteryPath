from fastapi.testclient import TestClient


def test_remote_ide_requires_https_exact_metadata_and_independent_session(factory, monkeypatch):
    app_id = "wx" + "1" * 16
    referer = f"https://servicewechat.com/{app_id}/devtools/page-frame.html"
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "cors",
        "X-MP-Client": "miniprogram",
        "User-Agent": "MicroMessenger wechatdevtools/2.0",
        "Referer": referer,
    }
    monkeypatch.setenv("MP_WECHAT_APP_ID", app_id)
    with TestClient(factory(), base_url="https://testserver") as client:
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        session = client.get("/api/v1/session", headers=headers)
        assert session.status_code == 200 and "Secure" in session.headers["set-cookie"]
        assert client.get("/api/v1/auth/me", headers=headers).json()["account"] is None
        for change in (
            {"Sec-Fetch-Mode": "no-cors"},
            {"User-Agent": "Mozilla/5.0"},
            {"X-MP-Client": ""},
            {"Referer": referer + "/other"},
            {"Referer": referer.replace(app_id, "wx" + "2" * 16)},
            {"Referer": referer.replace(".com/", ".com.example.org/")},
            {"Origin": "https://servicewechat.com"},
            {"Origin": "null"},
        ):
            result = client.get("/api/v1/session", headers=headers | change)
            assert result.status_code == 403 and result.json()["code"] == "ORIGIN_DENIED"
            assert "access-control-allow-origin" not in result.headers
            assert "set-cookie" not in result.headers
        for duplicate in ("Sec-Fetch-Site", "Sec-Fetch-Mode", "Referer", "User-Agent", "X-MP-Client"):
            repeated = list(headers.items()) + [(duplicate, headers[duplicate])]
            assert client.get("/api/v1/session", headers=repeated).status_code == 403
        monkeypatch.delenv("MP_WECHAT_APP_ID")
        assert client.get("/api/v1/session", headers=headers).status_code == 403
    monkeypatch.setenv("MP_WECHAT_APP_ID", app_id)
    with TestClient(factory(), base_url="http://testserver") as client:
        assert client.get("/api/v1/session", headers=headers).status_code == 403


def test_ide_fetch_metadata_does_not_weaken_browser_or_account_authorization(factory, monkeypatch):
    app_id = "wx" + "0" * 16
    expected = {
        "Sec-Fetch-Site": "same-site",
        "X-MP-Client": "miniprogram",
        "Referer": f"https://servicewechat.com/{app_id}/devtools/page-frame.html",
    }
    with TestClient(factory()) as client:
        monkeypatch.delenv("MP_WECHAT_APP_ID", raising=False)
        assert client.get("/api/v1/session", headers=expected).status_code == 403
        monkeypatch.setenv("MP_WECHAT_APP_ID", app_id)
        assert client.get("/api/v1/session", headers=expected).status_code == 200
        assert client.get("/api/v1/auth/me", headers=expected).json()["account"] is None
        for change in [
            {"Sec-Fetch-Site": "cross-site"},
            {"Origin": "https://another.example"},
            {"Origin": "null"},
            {"X-MP-Client": ""},
            {"Referer": "https://servicewechat.com.example.org/" + app_id + "/"},
            {"Referer": "https://servicewechat.com/" + app_id + "2/devtools"},
            {"Referer": "https://servicewechat.com/wx-other/devtools"},
            {"Referer": ""},
        ]:
            bad = client.get("/api/v1/session", headers=expected | change)
            assert bad.status_code == 403 and bad.json()["code"] == "ORIGIN_DENIED"
            assert "access-control-allow-origin" not in bad.headers
        extra = list(expected.items()) + [("Sec-Fetch-Site", "same-origin")]
        assert client.get("/api/v1/session", headers=extra).status_code == 403


def test_api_is_mounted_before_web_even_without_tutor(factory, tmp_path, monkeypatch):
    monkeypatch.delenv("MP_WECHAT_APP_ID", raising=False)
    monkeypatch.delenv("MP_WECHAT_APP_SECRET", raising=False)
    web = tmp_path / "components"
    web.mkdir()
    (web / "index.html").write_text("<main>Learning</main>")
    with TestClient(factory(web_dist=web)) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/v1/session").status_code == 200
        assert client.get("/api/v1/wechat/status").json()["loginAvailable"] is False
        response = client.post("/api/v1/wechat/login", json={"code": "test-case"})
        assert response.status_code == 503
