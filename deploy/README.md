# MasteryPath · Linux 生产部署、HTTPS、容量与可用性监测手册

本手册面向 Linux 生产部署与运维复核，覆盖硬件与拓扑对照、最小权限部署、HTTPS 反向代理、安全核对、重启与迁移升级、同一时点备份恢复、十进制容量核算及每分钟隔离可用性监测。备份与迭代一/二恢复脚本细节另见[备份与恢复演练](backup.md)。

## 1. 硬件规格与拓扑对照

以下对照《软件需求规约》V3.3 §5.1 与当前仓库实现，明确标注一致项与架构差异，不以单体部署替代双组规格结论。

| 维度 | V3.3 §5.1 目标规格 | 当前仓库实际部署形态 | 差异说明与演进边界 |
| --- | --- | --- | --- |
| 迭代一（个人空间） | 单机 ≥ 4 核 CPU、≥ 8 GB 内存、≥ 50 GB SSD | 单机单进程模块化单体（FastAPI + SQLite WAL + 静态 Web） | 资源下限与单机形态一致 |
| 迭代二（课程推广） | 应用组 ≥ 8 核 / 16 GB；数据检索组 ≥ 8 核 / 16 GB；在线存储试点 ≥ 50 GB、推广 ≥ 400 GB | **当前为单写实例 SQLite WAL 模块化单体**，应用、业务表、原件与检索索引（FTS5 + 词元向量）位于同一本地持久化卷上的单个 SQLite 文件 | **尚未拆分为应用组与独立数据检索组**；禁止跨主机通过 NFS/SMB 等网络文件系统挂载 SQLite WAL。当前单体的并发与检索承载上限以 P2（100/10、300/30）和 P3（1 万份×50 段）实测为准；面向长期 3,000 人全量高可用部署时，需演进为应用无状态水平扩展 + 独立数据库与检索服务组 |
| 运行与开发平台 | Linux 生产部署、macOS 开发环境 | 同左（Python 3.11–3.13 + Node 22.12+/24 构建静态资源） | 生产环境统一由 systemd + Nginx 托管 |
| 桌面与移动端 | 桌面 ≥ 1280×800（Chrome 110 / Edge 110 / Safari 16+）；iOS / Android 微信小程序 | Web 同源 SPA + 原生微信小程序复用 `/api/v1` | 小程序生产通信必须走有效 CA 签发的 HTTPS 域名 |

## 2. Linux 生产部署步骤

示例使用专用系统用户 `masterypath`、代码目录 `/opt/masterypath`、数据目录 `/var/lib/masterypath`、独立备份挂载目录 `/var/backups/masterypath` 及环境目录 `/etc/masterypath`。安装前确保系统已安装 Python 3.11–3.13、`uv`、Node 22.12+ 或 24、`nginx` 及 `tesseract-ocr`（含中文语言包 `chi_sim` 与 `eng`）。

### 2.1 创建专用系统用户与隔离目录

```sh
sudo useradd --system --home-dir /opt/masterypath --shell /usr/sbin/nologin masterypath
sudo useradd --system --home-dir /var/lib/masterypath-probe --shell /usr/sbin/nologin masterypath-probe
sudo install -d -o masterypath -g masterypath -m 0755 /opt/masterypath
sudo install -d -o masterypath -g masterypath -m 0700 /var/lib/masterypath /var/backups/masterypath
sudo install -d -o masterypath-probe -g masterypath-probe -m 0700 /var/lib/masterypath-probe
# 环境文件与 TLS 证书目录归 root 所有（systemd 在降权前以 root 读取 EnvironmentFile）
sudo install -d -o root -g root -m 0700 /etc/masterypath /etc/masterypath/tls
```

`/var/backups/masterypath` 应挂载独立于在线数据盘的受控存储卷，避免单盘故障导致在线库与备份同时受损。

### 2.2 安装依赖、构建前端与初始化数据库

将受核验的发布版本部署到 `/opt/masterypath` 后，以 `masterypath` 用户执行构建与迁移：

```sh
sudo -u masterypath -H bash -lc '
  cd /opt/masterypath
  make setup
  make build
  MP_DB=/var/lib/masterypath/masterypath.sqlite3 make migrate
'
```

按需初始化首个系统管理员（口令通过终端交互输入或受保护标准输入 `--password-stdin`，严禁写入命令行参数、日志或代码库）：

```sh
sudo -u masterypath -H bash -lc '
  cd /opt/masterypath
  MP_DB=/var/lib/masterypath/masterypath.sqlite3 \
    .venv/bin/python -m server.identity.admin create --username admin-ops --display-name 系统管理员
'
```

### 2.3 配置 `0600` 隔离环境文件

创建 `/etc/masterypath/masterypath.env` 并限制权限为仅 `root` 可读写（`root:root 0600`，systemd 在降权为 `masterypath` 前读取，避免非特权进程直接读取其它服务的环境文件）。**生产默认设置 `MP_REMOTE_ENABLED=0` 关闭外部模型与云端 OCR 外发**，未完成去标识评估与服务授权前不得开启：

```ini
# /etc/masterypath/masterypath.env (chown root:root && chmod 0600)
MP_DB=/var/lib/masterypath/masterypath.sqlite3
MP_ALLOWED_HOSTS=masterypath.example.edu,127.0.0.1,localhost
MP_REMOTE_ENABLED=0
MP_OCR_PROVIDER=tesseract
MP_OCR_LANG=chi_sim+eng
# 个人报告中文 PDF 字体路径（Linux 建议先安装 fonts-wqy-zenhei 等合法中文字体）：
# MP_REPORT_FONT=/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc
# 如需启用微信小程序后端换证与（获准后的）模板摘要，仅在服务端环境注入：
# MP_WECHAT_APP_ID=<replace-in-ops-only>
# MP_WECHAT_APP_SECRET=<replace-in-ops-only>
# MP_WECHAT_TEMPLATE_ID=
# MP_WECHAT_COUNT_FIELD=thing1
# MP_WECHAT_MINIPROGRAM_STATE=formal
# 仅在已获授权并完成去标识合规复核后，才可显式开启远程服务并填入凭据：
# MP_REMOTE_ENABLED=1
# MP_LLM_BASE_URL=https://api.deepseek.com
# MP_LLM_MODEL=deepseek-flash
# MP_LLM_MODELS=deepseek-flash
# MP_LLM_API_KEY=<replace-in-ops-only>
```

```sh
sudo chown root:root /etc/masterypath/masterypath.env
sudo chmod 0600 /etc/masterypath/masterypath.env
```

### 2.4 安装 systemd 服务与 Nginx HTTPS 反向代理

后端应用模板 [`masterypath.service`](masterypath.service) 仅监听 `127.0.0.1:8000`（单 worker 匹配 SQLite WAL 单写事务模型，并开启 `--proxy-headers --forwarded-allow-ips=127.0.0.1` 以信任本机反向代理传递的 TLS 协议头）；Nginx 模板 [`nginx-https.conf.example`](nginx-https.conf.example) 负责 TLS 终结与反向代理。

```sh
sudo install -m 0644 /opt/masterypath/deploy/masterypath.service /etc/systemd/system/masterypath.service
sudo systemctl daemon-reload
sudo systemctl enable --now masterypath.service
sudo systemctl status masterypath.service

# 按实际域名与证书路径调整 nginx 配置（私钥文件须 0600 且严禁入库）
sudo install -m 0644 /opt/masterypath/deploy/nginx-https.conf.example /etc/nginx/conf.d/masterypath.conf
sudo nginx -t && sudo systemctl reload nginx

# 同时安装每日 02:10 北京时间全备定时器（见 deploy/backup.md）
sudo install -m 0644 /opt/masterypath/deploy/masterypath-backup.service /etc/systemd/system/
sudo install -m 0644 /opt/masterypath/deploy/masterypath-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now masterypath-backup.timer
```

上线核验：

```sh
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -fsSI https://masterypath.example.edu/api/v1/health
```

## 3. HTTPS 与安全核对清单

部署放行与每次重大变更前，逐项核对以下基线：

| 核对类别 | 要求与实现机制 | 核验方式 |
| --- | --- | --- |
| TLS 1.2 / 1.3 与强制跳转 | 仅启用 `TLSv1.2` 与 `TLSv1.3`，关闭旧协议与弱套件；80 端口永久 301 跳转至 HTTPS；证书私钥 `0600` 保管 | 检查 `nginx -T`、TLS 握手协议版本及 80 跳转 |
| HSTS 与安全响应头 | Nginx 统一输出 `Strict-Transport-Security: max-age=31536000; includeSubDomains`（屏蔽上游重复头，若共享父域含纯 HTTP 子域请按需去掉 `includeSubDomains`；应用层直连 HTTPS 兜底为 `max-age=31536000`）、`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Referrer-Policy: same-origin`；`/api/` 固定返回 `Cache-Control: private, no-store` | `curl -fsSI https://<domain>/api/v1/health` |
| 反代转发头与同源 Cookie | Nginx 传递 `Host`、`X-Real-IP`、`X-Forwarded-For`、`X-Forwarded-Proto $scheme`，Uvicorn 启用 `--proxy-headers --forwarded-allow-ips=127.0.0.1`；`ApiBoundary` 核验 `Origin` 与 `https://<host>` 一致，会话 Cookie 带 `HttpOnly`、`SameSite=Strict`，HTTPS 下自动附加 `Secure` | 核对登录响应 `Set-Cookie` 及跨源请求被拒（403 `ORIGIN_DENIED`） |
| SSE 导师流不缓冲 | Nginx 对 `/api/v1/tutor/ask` 与 `/api/v1/` 显式设置 `proxy_buffering off`、`proxy_cache off`、`gzip off`、`proxy_http_version 1.1`、`Connection ""` 及足够 `proxy_read_timeout`，防止导师流式事件被代理缓冲卡顿 | 复核 Nginx 配置并在启用受控问答流时验证分片增量到达 |
| 请求体上限 | Nginx `client_max_body_size 21m` 与后端 `server/http.py` 的 20 MiB 文件上限 + multipart 元数据预算对齐，教师证明限 5 MiB、错题图片限 2 MB | 上传超限样例返回 413 |
| 加盐单向密码散列 | `server/identity/passwords.py` 采用 `scrypt-v1`（16 字节随机盐、`n=32768, r=8, p=2, dklen=32`）和恒定时间比对 `compare_digest`；会话表仅存令牌 SHA-256 摘要 | 抽检 `accounts.password_digest` 不含明文且同密码不同盐 |
| SQL 参数化查询 | 业务与检索层统一使用参数占位符绑定用户输入，指令与数据严格分离 | 自动化 SQL 注入反例测试（见 `tests/deploy/test_m5_ops.py`） |
| 前端转义与受限 KaTeX | React 默认文本转义，不拼接未过滤 HTML；数学公式通过 `web/src/study/MathText.tsx` 的受限 KaTeX 渲染（`trust: false`, `strict: 'error'`, `throwOnError: true`, `maxExpand: 500`, `maxSize: 15`，非法公式降级为纯文本） | 复查前端源码与公式渲染单测 |
| 禁用、锁定与 BR-13 验权 | 禁用账号立即撤销旧会话并拦截后续受保护操作与新登录；默认连续 5 次输错锁定 15 分钟（恢复不提前解锁，改密不解除禁用）；非管理员访问 `/api/v1/admin/*` 返回 403；作业签发、交卷、重发、问答流、引用与错题回看统一执行 BR-13 策略；每人每滚动 60 秒限 10 次问答/教练请求，不影响题卡交卷 | 权限与故障回归测试（`tests/deploy/test_m5_ops.py`、`tests/server/identity/`、`tests/integration/test_m5_quality_degradation.py`） |
| 敏感操作审计留痕（≥ 90 天） | 教师资格申请/审核、账号禁用/恢复/重置密码、系统参数变更、作业发布/延期、旧空间认领与业务变更同事务写入 `audit_events`；不写入口令、证明原件、邀请码、令牌或私人学习正文；数据库长期留存满足 ≥ 90 天要求，管理员可通过 `GET /api/v1/admin/audit` 按时间范围和动作查核 | 执行管理员变更后按时间窗和动作代码查询核对 |
| 外发去标识与零密钥入库 | 默认 `MP_REMOTE_ENABLED=0`；外发模型/OCR 仅接受经服务端脱敏/审批的数据；环境文件 `0600` 隔离；公开交付与版本库严禁含密钥、令牌、凭据或开发机绝对路径 | 每次交付前运行 `python3 tools/check_public.py` |

## 4. 重启、迁移升级、回退与同一时点恢复

### 4.1 平滑重启

```sh
sudo systemctl restart masterypath.service
sudo systemctl status masterypath.service
curl -fsS http://127.0.0.1:8000/api/v1/health
```

重启后验证原有有效会话仍可读取路径、进度与历史题卡记录。

### 4.2 迁移升级步骤（备份先行 + 两次幂等迁移）

1. **暂停写入流量并执行在线全备与校验**：
   ```sh
   sudo systemctl stop masterypath.service
   sudo -u masterypath -H bash -lc '
     cd /opt/masterypath
     .venv/bin/python -m deploy.backup daily \
       --database /var/lib/masterypath/masterypath.sqlite3 \
       --directory /var/backups/masterypath
     day=$(TZ=Asia/Shanghai date +%F)
     .venv/bin/python -m deploy.backup verify --snapshot "/var/backups/masterypath/full-$day"
   '
   ```
   若当日已存在常规全备且升级前有增量写入，请为升级前快照指定单独目录（如 `/var/backups/masterypath/pre-upgrade-YYYYMMDD-HHMM`）避免跳过当日既有备份。
2. **更新发布代码并构建依赖**：
   ```sh
   sudo -u masterypath -H bash -lc '
     cd /opt/masterypath
     make setup && make build
   '
   ```
3. **执行两次幂等 `make migrate`**：
   ```sh
   sudo -u masterypath -H bash -lc '
     cd /opt/masterypath
     MP_DB=/var/lib/masterypath/masterypath.sqlite3 make migrate
     MP_DB=/var/lib/masterypath/masterypath.sqlite3 make migrate
   '
   ```
   第一次应用新增迁移并在事务内自动执行 `PRAGMA foreign_key_check`；第二次必须输出“数据库结构已是最新。”且返回退出码 0。
4. **启动服务并复核**：
   ```sh
   sudo systemctl start masterypath.service
   curl -fsS http://127.0.0.1:8000/api/v1/health
   ```

### 4.3 升级回退步骤

- **严禁**删除 `schema_migrations` 表中的已应用记录以绕过版本校验，也禁止用旧代码直接挂载已执行新迁移的数据库。
- 必须按以下顺序回退：
  1. 停止 `masterypath.service` 与定时通知/探测任务，防止写入分叉。
  2. 留存故障现场数据库副本，核对升级窗口内是否产生需要人工登记的新增业务数据或授权变更。
  3. 使用 `deploy.backup restore` 将升级前已校验快照恢复到**全新文件名**（例如 `/var/lib/masterypath/masterypath-rollback-YYYYMMDD.sqlite3`）。
  4. 将 `/opt/masterypath` 切回与快照迁移清单完全匹配的旧版本代码，更新 `/etc/masterypath/masterypath.env` 中的 `MP_DB` 指向恢复后的新文件（`masterypath.service` 与 `masterypath-backup.service` 均加载该环境文件），再启动服务并核对健康检查与业务摘要。

### 4.4 迭代一 / 迭代二同一时点恢复与 FTS5 重建

业务记录、原件（`version_originals`）、作答快照、排期、历史引用与检索索引通过 SQLite 在线备份接口在同一时点落盘。详细操作与切换守则见 [deploy/backup.md](backup.md)。演练恢复使用新目标路径，不修改原快照和线上库：

```sh
# 迭代一快照（001～005，兼容 v1/v2 清单）
.venv/bin/python -m deploy.recovery --iteration 1 --snapshot <snapshot-dir> --destination <new-path-v1.sqlite3>

# 迭代二快照（001～009 账号课程阶段，或完整 001～011 含微信与错题）
.venv/bin/python -m deploy.recovery --iteration 2 --snapshot <snapshot-dir> --destination <new-path-v2.sqlite3>
```

`deploy.recovery` 会自动校验快照 SHA-256、SQLite 完整性与外键、迭代迁移集合匹配度，恢复到新路径后重建 FTS5 倒排索引（`INSERT INTO chunk_fts(chunk_fts) VALUES('rebuild')`），执行 `integrity-check` 验证倒排索引与 `online_terms` 完全一致，并断言**已下架/历史版本不会重新进入在线检索**，同时核对作答总数、当前排期指纹与历史引用指纹。

## 5. 数据容量核对（V3.3 表 4-2 十进制单位）

容量估算严格采用**十进制换算**（`1 GB = 1,000 MB = 1,000,000 KB`，`1 KB = 1,000 B`）。试点按 1 学期 18 周、500 人、10 门课估算；三年累计按 6 学期、3,000 人、60 门课估算（含历史版本与向量索引）。

| 数据类别 | 估算假设（试点 / 三年） | 试点（GB） | 三年（GB） |
| --- | --- | ---: | ---: |
| 账号与进度 | 每人 200 / 600 KB（含课程、路径与排期） | 0.10 | 1.80 |
| 资料原件 | 每课 20 / 40 份（5 MB/份），每人 2 / 6 份（2 MB/份） | 3.00 | 48.00 |
| 片段与索引 | 1,200 / 20,400 份，均 50 段 × 10 KB（含向量索引） | 0.60 | 10.20 |
| 对话与练习 | 每人 120 / 360 次会话（15 KB/次） | 0.90 | 16.20 |
| 错题及图片 | 每人 40 / 120 题，均含 400 KB 图像 + 10 KB 文本 | 8.20 | 147.60 |
| 报告与审计 | 每人 4 / 12 份（300 KB），每课 10 / 30 份（500 KB），日志 50 / 900 MB | 0.70 | 12.60 |
| **业务小计** | 以上六项业务数据合计 | **13.50** | **236.40** |
| **增量余量（30%）** | 辅助索引与增量快照缓冲（业务小计 × 0.30） | **4.05** | **70.92** |
| **在线合计** | **业务小计 × 1.30** | **17.55** | **307.32** |
| 独立 7 天全备参考 | 独立卷另计（不计入在线盘）：7 × 业务小计 ～ 7 × 在线合计 | 94.50 ～ 122.85 | 1,654.80 ～ 2,151.24 |

- **单图敏感性**：错题图像是体积主导项；若单图均值由 400 KB 升至 800 KB，试点业务体积将额外增加 `8.00 GB`（三年额外增加 `144.00 GB`）。
- **运维复核制度**：独立全备容量必须在独立卷另行规划，**每学期结束时**运行容量核对工具实测当前库字节、各核心表行数与单图/原件均值，动态复核磁盘余量：

```sh
# 校核 V3.3 表 4-2 十进制估算公式
.venv/bin/python -m deploy.capacity

# 结合当前运行库输出脱敏实测体积、核心表行数与单条均值
.venv/bin/python -m deploy.capacity --database /var/lib/masterypath/masterypath.sqlite3
```

## 6. 每分钟可用性监测与年度 99% 口径说明

依据 V3.3 §4.1，运行期应每分钟以**隔离测试账号**（不加入任何真实课程，仅操作本人专属私有路径 `__mp_availability_probe__`）执行完整闭环：**查看/签发题卡 → 提交作答 → 读取结果并校验一致**。

### 6.1 口径与纪律（严禁混淆短期窗口与年度 SLA）

- **计分口径**：按北京时间（`Asia/Shanghai`, `+08:00`）逐分钟建槽；单次探测超时上限默认 **5 秒**。观测时间窗内，**漏测分钟（`missedMinutes`）、超时分钟（`timeoutMinutes`）与错误分钟（`errorMinutes`）全部计为失败**。同一分钟槽若出现任意失败记录，该分钟槽即判失败，不通过重复补测掩盖故障。
- **短期观测 ≠ 年度达标**：`deploy.availability summarize` 强制输出 `"annualTargetPct": 99.0` 与 `"certifiesAnnualTarget": false` 并附带口径提示。短期测试/演练窗口（如 10 分钟、60 分钟或数天）仅证明该观测窗口内的服务响应状况，**严禁将短期窗口的 100% 或 ≥99% 观测值宣称为达成年度 99% 服务可用率目标**（全年需持续覆盖 525,600 / 527,040 分钟）。

### 6.2 初始化、手动演练与汇总命令

通过交互式无回显读取或 `root:root 0600` 环境文件提供隔离探测账号口令（切勿作为命令行明文参数写入 Shell 历史）。手动写入 `/var/lib/masterypath-probe/probe.jsonl` 时务必以 `masterypath-probe` 用户执行，避免以 root 建出 `0600` 账本导致后续 `masterypath-probe.service` 权限被拒：

```sh
# 1. 首次初始化隔离探测账号与专属私有路径（交互读入密码不留 Shell 历史，输出脱敏 JSON）
read -rs -p "Probe password: " MP_PROBE_PASSWORD && echo
printf '%s\n' "$MP_PROBE_PASSWORD" | sudo -u masterypath-probe -H /opt/masterypath/.venv/bin/python -m deploy.availability init-probe-account \
  --base-url https://masterypath.example.edu \
  --username mp_availability_probe \
  --password-stdin
unset MP_PROBE_PASSWORD

# 2. 执行单次探测并追加至脱敏 JSONL 账本（优先通过 systemd 单元或从受控 probe.env 注入）
sudo systemctl start masterypath-probe.service

# 3. 按指定北京时间起止分钟核对账本（包含漏测与超时统计）
sudo -u masterypath-probe -H /opt/masterypath/.venv/bin/python -m deploy.availability summarize \
  --ledger /var/lib/masterypath-probe/probe.jsonl \
  --start 2026-12-28T10:00+08:00 \
  --end 2026-12-28T10:59+08:00
```

### 6.3 Linux systemd 每分钟持续监测

创建 `root:root 0600` 权限环境文件 `/etc/masterypath/probe.env`（仅保存 `MP_PROBE_BASE_URL`、`MP_PROBE_USERNAME`、`MP_PROBE_PASSWORD`、`MP_PROBE_LEDGER=/var/lib/masterypath-probe/probe.jsonl`、`MP_PROBE_TIMEOUT=5.0`），然后安装 [`masterypath-probe.service`](masterypath-probe.service) 与 [`masterypath-probe.timer`](masterypath-probe.timer)：

```sh
sudo chown root:root /etc/masterypath/probe.env
sudo chmod 0600 /etc/masterypath/probe.env
sudo install -m 0644 /opt/masterypath/deploy/masterypath-probe.service /etc/systemd/system/
sudo install -m 0644 /opt/masterypath/deploy/masterypath-probe.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now masterypath-probe.timer
sudo systemctl list-timers masterypath-probe.timer
```

定时器配置 `Persistent=false`，确保服务或宿主机宕机错过的分钟不会被补跑，从而在账本汇总时如实计入 `missedMinutes` 失败数。日志使用 `journalctl -u masterypath-probe.service` 排查。每分钟隔离探针长期运行会持续产生探针账号的练习记录与过期会话，建议按学期容量复核周期（§5）观察该隔离账号表行数并按运维策略清理已过期会话与历史探针明细。
