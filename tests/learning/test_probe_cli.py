"""手动验收必须显式选择计费入口。只模拟配置检查，绝不调用外部服务。"""

import os
import runpy
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

from tests.learning.probe_cli import options


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setattr(
        os,
        "environ",
        {
            "MP_REMOTE_ENABLED": "1",
            "MP_LLM_BASE_URL": "https://example.invalid",
            "MP_EMBED_BASE_URL": "https://example.invalid",
            "MP_EMBED_MODEL": "previous-encoder",
            "MP_OCR_PROVIDER": "http",
        },
    )
    monkeypatch.setattr(sys, "argv", ["probe"])
    gate = ModuleType("tools.deepseek")
    gate.configure_probe = Mock()
    monkeypatch.setitem(sys.modules, "tools.deepseek", gate)
    return gate.configure_probe


def test_no_flag_never_loads_provider(monkeypatch, isolated):
    monkeypatch.setitem(sys.modules, "tools.deepseek", None)
    sys.argv.append("--tesseract")
    args = options(tesseract=True)
    assert args.tesseract and not args.deepseek
    assert os.environ["MP_REMOTE_ENABLED"] == "0"
    assert not os.environ["MP_LLM_BASE_URL"] and not os.environ["MP_EMBED_BASE_URL"]
    assert not os.environ["MP_EMBED_MODEL"] and os.environ["MP_OCR_PROVIDER"] == "tesseract"
    isolated.assert_not_called()


@pytest.mark.parametrize("flags", [[], ["--deep"], ["--deepseek=yes"]])
def test_chat_requires_exact_flag(flags, isolated):
    sys.argv.extend(flags)
    with pytest.raises(SystemExit) as exc:
        options(requires_chat=True)
    assert exc.value.code == 2
    isolated.assert_not_called()


def test_authorization_refusal_stops_probe(isolated):
    sys.argv.append("--deepseek")
    isolated.side_effect = SystemExit(73)
    with pytest.raises(SystemExit) as exc:
        options(requires_chat=True)
    assert exc.value.code == 73
    isolated.assert_called_once_with()


def test_authorized_chat_still_uses_builtin_retrieval(isolated):
    sys.argv.append("--deepseek")
    assert options().deepseek
    isolated.assert_called_once_with()
    assert not os.environ["MP_EMBED_BASE_URL"] and not os.environ["MP_EMBED_MODEL"]
    assert os.environ["MP_OCR_PROVIDER"] == "tesseract"


@pytest.mark.parametrize(
    "module",
    [
        "tests.learning.probe",
        "tests.learning.tutor.probe",
        "tests.learning.tutor.probe_grounding",
        "tests.learning.tutor.probe_correction",
        "tests.learning.test_coach_flow",
        "tests.learning.course.probe",
    ],
)
def test_every_command_stops_when_budget_check_rejects(module, isolated, monkeypatch):
    # 测试进程使用合成配置检查器。它会在创建数据库和首次模型请求前拒绝。
    sys.argv.append("--deepseek")
    isolated.side_effect = SystemExit(73)
    monkeypatch.delitem(sys.modules, module, raising=False)
    monkeypatch.setattr(
        "server.db.Database.connection", lambda *args, **kwargs: pytest.fail("应用提前启动")
    )
    monkeypatch.setattr(
        "learning.providers.remote.Endpoint.client", lambda *args, **kwargs: pytest.fail("意外外发")
    )
    with pytest.raises(SystemExit) as exc:
        if module == "tests.learning.test_coach_flow":
            # pytest 对 test_* 模块启用断言重写，其加载器不支持 run_module。
            runpy.run_path(str(Path(__file__).with_name("test_coach_flow.py")), run_name="__main__")
        else:
            runpy.run_module(module, run_name="__main__")
    assert exc.value.code == 73
    isolated.assert_called_once_with()
