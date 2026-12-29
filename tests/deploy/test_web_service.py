"""检查 Ubuntu 24.04 的 TLS 监听配置和部署文档中的健康检查方法。"""

import re
import shlex

from fastapi.testclient import TestClient

from server.db import ROOT
from server.main import create_app


def test_nginx_124_tls_listeners_enable_http2():
    config = (ROOT / "deploy/nginx-https.conf.example").read_text()
    # Ubuntu 24.04 自带的 Nginx 1.24 只识别 listen 参数形式。
    assert not re.search(r"^\s*http2\s+on;", config, re.MULTILINE)
    listeners = re.findall(r"^\s*listen\s+((?:\[::\]:)?443\s+[^;]+);", config, re.MULTILINE)
    assert {line.split()[0] for line in listeners} == {"443", "[::]:443"}
    assert all({"ssl", "http2"} <= set(line.split()) for line in listeners)


def test_documented_https_probe_uses_a_supported_method(tmp_path, monkeypatch):
    monkeypatch.setenv("MP_ALLOWED_HOSTS", "masterypath.example.edu")
    manual = (ROOT / "deploy/README.md").read_text()
    probes = [
        line
        for line in manual.splitlines()
        if line.startswith("curl ") and "https://" in line and "/api/v1/health" in line
    ]
    assert probes
    app = create_app(tmp_path / "demo.sqlite3", include_learning=False, engine=object())
    with TestClient(app, base_url="https://masterypath.example.edu") as client:
        for probe in probes:
            args = shlex.split(probe)
            url = next(item for item in args if item.startswith("https://"))
            head = any(a == "--head" or (a.startswith("-") and "I" in a) for a in args)
            response = client.request("HEAD" if head else "GET", url)
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
            assert response.headers["cache-control"] == "private, no-store"
