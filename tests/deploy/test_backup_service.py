"""日备任务须依赖独立挂载点，并使用应用正在写入的数据库。"""

import json
import os
import shlex
import subprocess
import sys
from configparser import ConfigParser
from pathlib import Path

from deploy.backup import verify
from server.db import ROOT, Database
from server.migrate import migrate


def test_backup_unit_checks_mount_before_creating_snapshot():
    unit = ConfigParser(interpolation=None)
    unit.read(ROOT / "deploy/masterypath-backup.service")
    command = shlex.split(unit["Service"]["ExecStart"])
    destination = command[command.index("--directory") + 1]
    assert destination == "/var/backups/masterypath"
    assert unit["Unit"].get("RequiresMountsFor") == destination
    assert unit["Unit"].get("AssertPathIsMountPoint") == destination


def test_daily_uses_the_same_database_after_recovery(tmp_path):
    # 恢复后的文件名可变，定时任务跟随主服务的 MP_DB。
    main, backup = (ConfigParser(interpolation=None) for _ in range(2))
    main.read(ROOT / "deploy/masterypath.service")
    backup.read(ROOT / "deploy/masterypath-backup.service")
    assert main["Service"]["EnvironmentFile"] == backup["Service"]["EnvironmentFile"]
    command = shlex.split(backup["Service"]["ExecStart"])
    command[0] = sys.executable
    command[command.index("--directory") + 1] = str(tmp_path / "backups")
    source = Database(tmp_path / "restored class.sqlite3")
    migrate(source)
    with source.transaction(write=True) as db:
        db.execute("INSERT INTO learners VALUES ('sample',1)")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env={"PATH": os.environ["PATH"], "MP_DB": str(source.path)},
        capture_output=True,
        text=True,
        check=True,
    )
    archive = Path(json.loads(result.stdout)["snapshot"])
    assert verify(archive)["summary"]["counts"]["learners"] == 1
