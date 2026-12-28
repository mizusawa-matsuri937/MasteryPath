import socket
import sys
import threading
import time

import pytest

from tools.launch import available, models, process, wait_until


def test_developer_launcher_refuses_busy_port():
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        bound.listen(1)
        assert not available(bound.getsockname()[1])


def test_skips_model_when_uninstalled_without_downloading(monkeypatch, tmp_path):
    monkeypatch.setattr("tools.launch.LAB", tmp_path)
    with models("auto", threading.Event()) as handle:
        assert handle is None
    assert not list(tmp_path.iterdir())
    with pytest.raises(RuntimeError, match="下载"):
        with models("local", threading.Event()):
            pass


def test_launcher_closes_only_its_own_process_when_startup_fails():
    with pytest.raises(RuntimeError, match="超时"):
        with process([sys.executable, "-c", "import time\ntime.sleep(30)"]) as child:
            wait_until(child, lambda: False, threading.Event(), time.monotonic())
    assert child.poll() is not None
