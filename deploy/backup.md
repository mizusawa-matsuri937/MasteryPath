# 学习空间与课程的每日备份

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

[备份服务](masterypath-backup.service)和应用从同一个环境文件读取 `MP_DB`。两者都以 `masterypath` 用户运行，数据库及 WAL 应位于 `/var/lib/masterypath` 内。恢复后若改用其他路径，需同时核对两个服务的 `ReadWritePaths`。

将独立卷挂在 `/var/backups/masterypath`，挂载后再给服务用户写权限。服务会等待挂载并检查目录是否确为挂载点。若卷掉线或漏挂，任务启动失败，避免把全备写进系统盘。更换备份目录时同步调整 `RequiresMountsFor`、`AssertPathIsMountPoint`、`ReadWritePaths` 和 `--directory`。直接调用 Python 脚本不经过 systemd，需自己检查目标卷。

安装服务及[定时器](masterypath-backup.timer)后，先检查实际设备，再手动备份并复核。以下命令由部署管理员执行。

```sh
set -e
cd /opt/masterypath
findmnt --mountpoint /var/backups/masterypath
sudo systemctl daemon-reload
sudo systemctl start masterypath-backup.service
day=$(TZ=Asia/Shanghai date +%F)
sudo -u masterypath .venv/bin/python -m deploy.backup verify \
  --snapshot "/var/backups/masterypath/full-$day"
sudo systemctl enable --now masterypath-backup.timer
systemctl list-timers masterypath-backup.timer
```

每天北京时间 02:10 开始全备。停机后只补做当日备份，无法补回停机期间的数据。挂载失败可查 `journalctl -u masterypath-backup.service`，恢复挂载后手动重跑上面的命令。

若当天将 `MP_DB` 切换到恢复后的新文件，已有同日快照会触发同源保护。保留旧快照，把 `--directory` 改为已挂载卷内的新子目录，校验命令也指向该子目录。挂载检查仍针对卷根目录。修改服务后执行 `sudo systemctl daemon-reload`，再次备份并核验。

## 迭代二的每日快照和两轮恢复验收

仍使用同一日备命令和七个北京时间自然日的轮换规则。新快照采用 `masterypath/full/v2` 清单，除原件、版本和学习历史外，记录账号、资质、课程、成员、作业、配置、错题、错题轮次、微信绑定与投递账本等已存在表的计数。另按稳定顺序计算作答、当前排期及历史引用的核对摘要，不在清单中写入学生、题面、凭据或具体答案。恢复兼容迭代一旧清单。摘要用于发现损坏，快照与清单都应放在独立、受保护的存储上。

在仓库根目录运行下列脚本。将示例目录和日期换成实际备份位置。两次恢复必须使用不同的新目标。两种模式都检查全库完整性、外键、快照与原件，重建新目标中的 FTS5，再核对生效索引、实际作答、在排轮次及历史出处。原备份不受修改。

~~~sh
.venv/bin/python -m deploy.recovery --iteration 1 --snapshot .local/first/full-2026-12-30 --destination .local/restore-first.sqlite3
.venv/bin/python -m deploy.recovery --iteration 2 --snapshot .local/second/full-2026-12-30 --destination .local/restore-second.sqlite3
.venv/bin/python -m pytest -q tests/server/reports/test_recovery.py tests/server/test_backup.py
~~~

第一条接受迭代一的正式 001～005。第二条接受 001～009 账号课程阶段或包含 010 和 011 的完整迭代二。单独拼入微信或错题迁移的中间状态不能作为完整迭代二交付。恢复后若需要升级，先备存恢复副本，设置 `MP_DB` 指向另一份工作副本，再按目标代码运行迁移。回退旧版本时切回原快照和与其匹配的代码，禁止删除已应用的迁移记录来绕过校验。

正式切换时先停止写入及通知任务。在目标库核验备份后的授权变更、账户停用、密码与会话撤销和投递状态。未能核实时保持隔离，防止旧凭据或已退订授权恢复生效。恢复演练不会连接微信，不会发送通知。完整迭代二演练另校验错题原图、练习轮次及发送结果。
