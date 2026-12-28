from fastapi.testclient import TestClient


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
