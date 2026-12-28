"""Process-local timing harness self-test. Never mounted by the product server."""

import json
from unittest.mock import patch

from learning.providers.remote import Endpoint


class Example:
    endpoint = Endpoint("")
    model = "OFFLINE-TIMING-TEST"

    def stream(self, messages, **params):
        yield "这是计时替身返回的"
        yield "合成资料示例，不能用于评估真实导师。[1]"

    def complete(self, messages, **params):
        system = messages[0]["content"]
        if "知识地图" in system:
            return json.dumps(
                {
                    "modules": [
                        {"title": title, "points": [{"name": name, "type": "概念"} for name in points]}
                        for title, points in (
                            ("进程", ["进程调度", "同步"]),
                            ("存储", ["内存管理", "分页"]),
                            ("设备", ["输入输出", "文件"]),
                        )
                    ]
                }
            )
        if "学习教练" in system:
            return json.dumps(
                {"action": "EXPLAIN", "text": "计时替身。请说明就绪进程的运行条件。", "kind": "SINGLE"}
            )
        raise AssertionError("未预期的生成请求")


def provider():
    return patch("server.settings.chat", return_value=Example())
