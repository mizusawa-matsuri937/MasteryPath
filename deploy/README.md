# MasteryPath 云端课堂部署

网页和小程序共用一套 FastAPI 接口。服务器用一个进程处理请求，SQLite 开启 WAL，账号、原件、作答、复习计划和检索索引保存在同一个文件里。数据库放在本机挂载的持久盘上，独立卷保存备份。不要用 NFS 或 SMB 在多台机器间共享 SQLite 文件。

| 场景 | 配置和验证范围 |
| --- | --- |
| 课程答辩 | Google Compute Engine 单机，Ubuntu 24.04、4 GiB 内存、20 GiB 系统与数据盘、10 GiB 独立备份盘。用合成班级演示登录、交卷、报告和跨端同步。 |
| 个人空间目标 | 需求规约 §5.1 要求单机至少 4 核、8 GB 内存、50 GB SSD。 |
| 课程推广目标 | 应用组和数据检索组各至少 8 核、16 GB 内存。在线存储试点至少 50 GB，推广至少 400 GB。 |

答辩机低于上述目标规格，按演示时间开关机。它尚未拆分成两组服务器，也未进行生产规模的负载测试。P2 并发交卷、P3 万份资料检索的测试条件见[验收规格](../docs/spec.md#performance)。

## 1. 准备主机

示例面向独立 Linux 主机。安装 Python 3.11～3.13、支持 JSON 和 FTS5 的 SQLite、uv、Make、Node 22.12+ 或 24、npm、Nginx 和 Tesseract（含 `chi_sim`、`eng`）。确保构建工具可供服务用户运行。报告导出中文 PDF 时，按[字体说明](../server/reports/README.md)配置可用字体。

```sh
sudo useradd --system --home-dir /opt/masterypath --shell /usr/sbin/nologin masterypath
sudo install -d -o masterypath -g masterypath -m 0755 /opt/masterypath
sudo install -d -o masterypath -g masterypath -m 0700 /var/lib/masterypath
sudo install -d -m 0700 /var/backups/masterypath /etc/masterypath /etc/masterypath/tls
```

挂载独立备份卷并配置开机挂载。用 `findmnt` 确认挂载点和设备，确保备份盘与数据盘独立。挂载成功后再设置目录权限。

```sh
findmnt --mountpoint /var/backups/masterypath &&
  sudo install -d -o masterypath -g masterypath -m 0700 /var/backups/masterypath
```

把核验过的源码复制到 `/opt/masterypath`，不要带入开发机的 `.local`、虚拟环境或账号文件。首次运行以下命令完成构建和迁移。管理员通过终端交互初始化，口令不进命令行。

```sh
cd /opt/masterypath
sudo -u masterypath -H make setup
sudo -u masterypath -H make build
sudo -u masterypath -H env MP_DB=/var/lib/masterypath/masterypath.sqlite3 make migrate
sudo -u masterypath -H env MP_DB=/var/lib/masterypath/masterypath.sqlite3 \
  .venv/bin/python -m server.identity.admin create --username admin-ops --display-name 系统管理员
```

## 2. 连接网页与小程序

在 `/etc/masterypath/masterypath.env` 写入下列配置，域名改为本站域名。文件归 `root:root` 所有，权限 `0600`。systemd 读取环境后以专用用户启动服务。

```ini
MP_DB=/var/lib/masterypath/masterypath.sqlite3
MP_ALLOWED_HOSTS=masterypath.example.edu,127.0.0.1,localhost
MP_REMOTE_ENABLED=0
MP_OCR_PROVIDER=tesseract
MP_OCR_LANG=chi_sim+eng
```

默认关闭外部模型及云端 OCR。启用前先确认资料授权和[去标识规则](../learning/providers/README.md)。[微信应用凭据](../server/wechat/README.md)只在服务端配置。使用独立凭据文件时，仅给主服务增加 `EnvironmentFile`，不让备份和探测任务加载。小程序的 API 地址指向同一站点的 `/api/v1`。已有课程的学生先用账号密码登录，再从「我的」绑定微信。

从仓库根目录安装[应用服务](masterypath.service)。它只监听回环地址，使用单个 worker，并且只信任本机反向代理的转发头。

```sh
sudo install -m 0644 deploy/masterypath.service deploy/masterypath-backup.service \
  deploy/masterypath-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now masterypath.service
curl -fsS --retry 8 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/api/v1/health
```

按[日备说明](backup.md)手动生成并校验第一份快照，再启用定时器。北京时间每天 02:10 执行全备。停机调试前另选新目录备份，避免遗漏当天日备之后的变化。

### 配置 HTTPS

[域名站点模板](nginx-https.conf.example)采用 Nginx 1.24 支持的 `listen … ssl http2` 语法。复制后修改主机名和证书路径，私钥归 root 所有，权限为 `0600`。检查发行版默认站点是否也声明了同一监听端口的 `default_server`。已有站点时应先协调默认主机和证书配置。

```sh
sudo install -m 0644 deploy/nginx-https.conf.example /etc/nginx/conf.d/masterypath.conf
sudoedit /etc/nginx/conf.d/masterypath.conf
sudo nginx -t && sudo systemctl reload nginx
curl -fsSi https://masterypath.example.edu/api/v1/health
```

最后一条用 GET 同时打印响应头和正文。检查状态码 200 和 `{"status":"ok"}`。这个接口只注册 GET，`curl -I` 请求的是 HEAD，不能据此判断服务是否可用。

答辩机采用固定公网 IP 和短期 IP 证书。上面的模板默认拒绝未知 TLS 主机，直接将域名换成 IP 可能导致握手失败。IP 站点需把证书配置在 443 默认主机，限制 Host 为本站地址，保留证书验证路径，开机时检查续签，换证后重新加载 Nginx。正式小程序需要在微信后台配置合法 HTTPS 域名，详见[小程序接入](../miniprogram/README.md)。

### 上线检查

- 确认 HTTP 跳转至 HTTPS，TLS 只允许 1.2 和 1.3。检查 HSTS、`nosniff`、`SAMEORIGIN` 和 API 的 `private, no-store`。使用 HSTS 的 `includeSubDomains` 前确认全部子域支持 HTTPS。
- 登录后确认 Cookie 具有 `HttpOnly`、`Secure`、`SameSite=Strict`，跨站写入被拒。保留原始 Host、Origin 及微信来源信息。不要把 Cookie、口令或学员资料写入日志。
- 反代允许 21 MiB 请求，应用仍执行 20 MiB 文件限制。教师证明上限 5 MiB，错题图上限 2 MB。启用导师时检查事件流分段到达，保持代理缓冲、缓存和压缩关闭。
- 在隔离环境验证加盐密码、参数化查询、页面转义、受限公式、账号锁定与禁用、跨班权限和作业提示。审核、授权、账号及配置变更留痕至少 90 天。详见[身份权限](../server/identity/README.md)和[运维回归](../tests/deploy/test_m5_ops.py)。交付前运行 `python3 tools/check_public.py`。

## 3. 重启、升级和回退

普通重启用 `sudo systemctl restart masterypath.service`。等 GET 健康检查通过，用原账号核对课程、作答历史和最新复习时间。

升级前停写，暂停启用中的探针与通知任务。核对当前 `MP_DB`，示例中的路径必须与实际服务一致。为本次升级创建单独目录，即使当天执行过日备也会生成新快照。

```sh
set -e
cd /opt/masterypath
sudo systemctl stop masterypath.service
findmnt --mountpoint /var/backups/masterypath
db=/var/lib/masterypath/masterypath.sqlite3
dir=$(sudo -u masterypath mktemp -d /var/backups/masterypath/upgrade-XXXXXXXX)
sudo -u masterypath .venv/bin/python -m deploy.backup daily --database "$db" --directory "$dir"
snapshot=$(sudo -u masterypath find "$dir" -maxdepth 1 -name 'full-*' -type d)
sudo -u masterypath .venv/bin/python -m deploy.backup verify --snapshot "$snapshot"
```

记下快照路径和旧代码版本。切换到新版本，重新执行构建，使用同一数据库运行两次迁移。第二次应提示数据库结构已是最新。启动服务后重复登录与历史核验，通过后再恢复写入和定时任务。

回退时先停写，保留故障库及新增业务数据。将升级前快照恢复至新文件，切回匹配的旧代码并更新 `MP_DB`。核对备份之后的账号禁用、会话撤销、权限和通知状态，避免失效权限恢复。禁止删除迁移记录或用旧代码打开新库。[两次迭代恢复演练](backup.md)还会重建 FTS5，核对作答、排期与历史引用。

## 4. 数据容量

需求规约表 4-2 使用十进制容量。试点覆盖 1 学期、500 人、10 班，三年累计 6 学期、3,000 人、60 班。

| 容量（GB） | 试点 | 三年 |
| --- | ---: | ---: |
| 账号与进度 | 0.10 | 1.80 |
| 资料原件 | 3.00 | 48.00 |
| 片段与索引 | 0.60 | 10.20 |
| 对话与练习 | 0.90 | 16.20 |
| 错题及图片 | 8.20 | 147.60 |
| 报告与审计 | 0.70 | 12.60 |
| 业务小计 | 13.50 | 236.40 |
| 加 30% 后的在线总量 | 17.55 | 307.32 |
| 七天全备独立卷估算 | 94.50～122.85 | 1,654.80～2,151.24 |

错题照片是最大项。单张均值从 400 KB 增至 800 KB 时，两档业务量分别增加 8 GB 和 144 GB。每学期结束后用 `deploy.capacity` 对照公式，核对实际库大小、核心表行数、单图与原件均值，并单独检查备份卷余量。

```sh
.venv/bin/python -m deploy.capacity
sudo -u masterypath .venv/bin/python -m deploy.capacity --database /var/lib/masterypath/masterypath.sqlite3
```

## 5. 按分钟检查可用性

使用独立账号及私有路径，每分钟签发题卡、提交并回读结果。该账号不能加入真实课程。探针使用独立 Linux 用户，无权读取业务库和备份。用 Bash 在工程根目录初始化，交互输入一次专用密码。

```sh
cd /opt/masterypath
sudo useradd --system --home-dir /var/lib/masterypath-probe --shell /usr/sbin/nologin masterypath-probe
sudo install -d -o masterypath-probe -g masterypath-probe -m 0700 /var/lib/masterypath-probe
read -rs -p "探针密码 " MP_PROBE_PASSWORD && echo
printf '%s\n' "$MP_PROBE_PASSWORD" | sudo -u masterypath-probe -H .venv/bin/python \
  -m deploy.availability init-probe-account --base-url https://masterypath.example.edu --password-stdin
unset MP_PROBE_PASSWORD
```

将相同账号配置到 `/etc/masterypath/probe.env`，属主 root，权限 `0600`。设置 `MP_PROBE_BASE_URL`、`MP_PROBE_USERNAME`（默认 `mp_availability_probe`）、`MP_PROBE_PASSWORD`、`MP_PROBE_LEDGER=/var/lib/masterypath-probe/probe.jsonl` 和 `MP_PROBE_TIMEOUT=5`。

```sh
sudo install -m 0644 deploy/masterypath-probe.service deploy/masterypath-probe.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start masterypath-probe.service
sudo systemctl enable --now masterypath-probe.timer
sudo systemctl list-timers masterypath-probe.timer
sudo -u masterypath-probe -H .venv/bin/python -m deploy.availability summarize \
  --ledger /var/lib/masterypath-probe/probe.jsonl \
  --start 2026-12-28T10:00+08:00 --end 2026-12-28T10:59+08:00
```

汇总时换成实际观测起止分钟。超时、出错和漏测均记失败，同一分钟多次探测有一次失败就算失败。定时器不补跑错过的分钟。结果中的 `certifiesAnnualTarget` 固定为 `false`，短期演练只说明测试窗口内的情况，年度 99% 目标需要全年记录。失败时查 `journalctl -u masterypath-probe.service`，定期检查探针账本和隔离账号数据的增长。
