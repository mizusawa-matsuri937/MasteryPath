"""Ubuntu 24.04 的 Nginx 1.24 监听语法。"""

import re

from server.db import ROOT


def test_nginx_124_tls_listeners_enable_http2():
    config = (ROOT / "deploy/nginx-https.conf.example").read_text()
    # Ubuntu 24.04 自带的 Nginx 1.24 只识别 listen 参数形式。
    assert not re.search(r"^\s*http2\s+on;", config, re.MULTILINE)
    listeners = re.findall(r"^\s*listen\s+((?:\[::\]:)?443\s+[^;]+);", config, re.MULTILINE)
    assert {line.split()[0] for line in listeners} == {"443", "[::]:443"}
    assert all({"ssl", "http2"} <= set(line.split()) for line in listeners)
