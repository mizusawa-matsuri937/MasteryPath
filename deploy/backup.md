# 个人学习空间的每日备份与恢复

业务表、原件、题卡、作答快照、排期、问答引用和检索索引放在同一个 SQLite 数据库。服务运行时用 SQLite 在线备份接口取得一致快照。直接复制正在写入的主文件可能遗漏 WAL 中的提交。

## 本地演练

在已安装依赖的仓库根目录执行。先用独立数据库完成学习和资料替换，再运行备份。默认路径为 `.local/masterypath.sqlite3`，若使用自定义数据库，请把以下命令的 `--database` 改为相同路径。

```sh
.venv/bin/python -m deploy.backup daily --database .local/masterypath.sqlite3 --directory .local/backups
day=$(TZ=Asia/Shanghai date +%F)
.venv/bin/python -m deploy.backup verify --snapshot ".local/backups/full-$day"
.venv/bin/python -m deploy.backup restore --snapshot ".local/backups/full-$day" --destination .local/restored.sqlite3
MP_DB=.local/restored.sqlite3 .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8010
```

核对总作答数、等待轮次数、原件数和引用数。使用备份时仍有效的会话核对历史反馈、最新排期和已替换的原件。默认服务与恢复实例即使端口不同，也可能共享浏览器 Cookie，建议分开验证。原会话只保存在原浏览器中，不要把 Cookie 复制到日志或交付文件。

- 每天首次成功生成 `full-YYYY-MM-DD/`，内含 `snapshot.sqlite3` 和 `metadata.json`。同一天再次运行复核已有全备，避免覆盖。另需单独演练时指定新的备份目录。
- 完成新备份或核验成功后，保留北京时间当天及前 6 天。仅轮换与当前数据库同源、完整且无其他文件的过期快照。损坏、混合或来源不明的目录交由维护者核查。清单校验用于检测损坏，应把包含完整个人记录的备份放在受控、独立的卷上。
- 恢复只允许全新文件名，拒绝已存在的数据库和日志。验证文件哈希、SQLite 完整性、外键和索引在线状态后再切换。正式切换前暂停写入，保留原数据，核对恢复点和恢复点之后的业务差异，再用新的 `MP_DB` 启动。切回原路径前也要先停写，避免分叉。
- 在仓库根目录执行 `.venv/bin/python -m pytest -q tests/server/test_backup.py` 可复验十个模拟日期、同时备份、损坏拒绝、M1 升级、在途事务隔离及恢复后的旧版第 8 页与新版第 10 页。

## Linux 定时执行

部署模板为 [服务单元](masterypath-backup.service) 和 [定时器](masterypath-backup.timer)。模板使用 `masterypath` 系统用户、`/opt/masterypath` 工程、`/var/lib/masterypath/masterypath.sqlite3` 数据库及 `/var/backups/masterypath` 独立备份目录。安装前按实际环境更新服务单元，确保专用用户能读取数据库及 WAL、持有备份目录。将模板放入 `/etc/systemd/system/` 后，由部署维护者运行以下命令。

```sh
systemctl daemon-reload
systemctl start masterypath-backup.service
systemctl status masterypath-backup.service
systemctl enable --now masterypath-backup.timer
systemctl list-timers masterypath-backup.timer
```

每天北京时间 02:10 开始全备。停机错过的任务会在定时器恢复后补做当日备份，无法补回过去日期的数据。使用 `journalctl -u masterypath-backup.service` 检查失败，定期在独立路径演练恢复。测试未在开发机启用系统定时任务。
