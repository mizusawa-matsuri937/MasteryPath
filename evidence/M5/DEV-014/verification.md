# DEV-014 · 部署手册、HTTPS 基线、容量核对、P2 并发、可用性探针与故障恢复验证记录

2026-12-28，关联 [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14)，覆盖 T-AUTH、T-CLASS、T-HW、T-REV、T-STAT、T-QA 与 P2（部署、权限安全、故障隔离、容量核对、备份恢复及每分钟可用性监测口径）。本记录包含 `part2` 在独立分支 `feature/dev-014-ops` 完成的工程交付、17 项离线运维/恢复自测，以及在基线候选 `d343906` 上串行完成的 P2 两档并发交卷实测、本机 TLSv1.3 HTTPS 实测、迭代一/二命令行恢复演练与 3 分钟实时可用性观测窗口。

## 1. 基线与交付物

- **代码基线**：以 M4 主线合并提交 `d343906` 为起点，在 `feature/dev-014-ops` 分支实施。
- **测试环境**：macOS 26.5.1 arm64、Python 3.11.15、SQLite 3.53.1、FastAPI 0.169.1、httpx 0.29.0、pytest 9.2.0。复用仓库既有 Python 环境，未新增或修改依赖锁文件；未调用真实 DeepSeek API，未读取 `.local/evaluation.sqlite3` 或任何凭据文件，未启动本地模型或真实微信平台；§2 离线单测不启动 Chrome（§3.1 P2 并发交卷实测在隔离测试进程中启动 Chrome）。
- **交付清单**：
  - Linux 生产部署、HTTPS、安全、升级回退、容量与监测手册：[deploy/README.md](../../../deploy/README.md)（衔接[备份恢复手册](../../../deploy/backup.md)）
  - 生产服务与反向代理模板：[deploy/masterypath.service](../../../deploy/masterypath.service)、[deploy/nginx-https.conf.example](../../../deploy/nginx-https.conf.example)
  - 每分钟隔离可用性探针及定时单元：[deploy/availability.py](../../../deploy/availability.py)、[deploy/masterypath-probe.service](../../../deploy/masterypath-probe.service)、[deploy/masterypath-probe.timer](../../../deploy/masterypath-probe.timer)
  - V3.3 表 4-2 十进制容量核对与数据库脱敏实测工具：[deploy/capacity.py](../../../deploy/capacity.py)
  - M5 离线运维、安全、故障与恢复自动化测试：[tests/deploy/test_m5_ops.py](../../../tests/deploy/test_m5_ops.py)

## 2. 已完成的离线与本机自测结果

在工作树根目录使用受控离线环境变量（`MP_REMOTE_ENABLED=0`）执行全部检查，均退出 0：

| 检查项 | 执行命令 | 实测结果 |
| --- | --- | --- |
| M5 运维/安全/故障/容量/可用性 + 备份与两轮恢复回归 | `PYTHONPATH=. .venv/bin/python -m pytest -q tests/deploy/test_m5_ops.py tests/server/test_backup.py tests/server/reports/test_recovery.py` | **17 项全部通过**（`test_m5_ops.py` 12 项、`test_backup.py` 3 项、`test_recovery.py` 2 项），退出 0，无跳过、无警告 |
| 公开交付脱敏与边界扫描 | `python3 tools/check_public.py` | **0 项问题**，退出 0（确认无绝对路径、密钥、凭据或受限文件） |
| 协作文档链接与规格一致性检查 | `python3 tools/check.py` | 本地链接、21 个用例、10 组验收、15 项任务及 M1 样例检查通过，退出 0 |
| 静态代码质量检查 | `.venv/bin/python -m ruff check server learning contracts tests deploy tools --extend-select E9,F63,F7,F82` | `All checks passed!`，退出 0 |
| 空白与补丁格式检查 | `git diff --check` | 无输出，退出 0 |

### 2.1 分项离线核验要点（来自 `tests/deploy/test_m5_ops.py`）

1. **V3.3 表 4-2 十进制容量核对（`deploy.capacity`）**：
   - 采用十进制换算（`1 GB = 1,000 MB = 1,000,000 KB`）精确校核：
     - 试点（500 人 / 10 班，1,200 份资料）：6 项业务小计 **13.50 GB**，30% 余量 **4.05 GB**，在线合计 **17.55 GB**；单图均值 800 KB 敏感性额外增加 **8.00 GB**；7 天独立全备参考 **94.50 ～ 122.85 GB**（另计，不计入在线盘）。
     - 三年累计（3,000 人 / 60 班，20,400 份资料）：6 项业务小计 **236.40 GB**，30% 余量 **70.92 GB**，在线合计 **307.32 GB**；单图均值 800 KB 额外增加 **144.00 GB**。
   - 对 11 迁移合成库执行 `inspect_database` 与 CLI `python -m deploy.capacity --database`，实测 `version_originals`（24.0 KB 均值）、`chunks`、`mistake_images` 行数与字节均值准确，输出 JSON 不含绝对路径或任何业务原文。
2. **每分钟隔离可用性探针（`deploy.availability`）**：
   - 通过真实 FastAPI 路由完成隔离账号初始化与闭环探测（查看/签发题卡 → 提交作答 → 读取结果并校验一致），验证对真实学习者的路径、进度、作答与排期零干扰；JSONL 账本权限为 `0600`，不含密码、Cookie、令牌、题干或答案正文。
   - 验证超 5 秒预算及 `httpx.ReadTimeout` 均严格记为 `TIMEOUT`；10 分钟窗口含 2 分钟漏测、1 分钟超时、1 分钟同槽混入 `ERROR` 时，实算 `observedMinutes=10`、`succeededMinutes=6`、`failedMinutes=4`（`missedMinutes=2`、`timeoutMinutes=1`、`errorMinutes=1`）、`observedAvailabilityPct=60.0`。
   - 验证连续 3 轮 100% 全部成功窗口下，仍强制输出 `"annualTargetPct": 99.0`、`"certifiesAnnualTarget": false` 及短期窗口不可宣称年度达标的口径提示；验证 `run_window` 相邻轮次休眠扣减本轮实际探测耗时（`max(0.0, interval_seconds - elapsed)`）以避免长窗漂移跳槽。
3. **独立故障核验（与 P2 正常负载分离）**：
   - **同标识并发重发去重**：6 路线程并发提交相同 `attemptId` + 相同答案，全部返回一致 200 获准结果，数据库 `answers` 仅 1 行、`review_rounds` 仅 1 条 `SCHEDULED`、`progress.mastery` 仅更新一次；同 `attemptId` 提交异答返回 `409 ATTEMPT_CONFLICT`，原记录未被覆盖。
   - **写入失败全事务回滚**：通过 SQLite `BEFORE INSERT ON review_rounds` 触发器注入故障，提交返回 `503 STORAGE_UNAVAILABLE`，核查 `answers`、`progress`、`review_rounds` 三表完全回滚保持前置原值；移除故障后重交同一 `attemptId` 正常落库。
4. **安全、权限、HTTPS 响应头与审计留痕**：
   - 验证 `accounts.password_digest` 为 `scrypt-v1` 加盐单向散列（无明文、相同口令不同随机盐）；
   - 验证登录、管理员检索、资料检索与邀请码预览对 SQL 注入样例均由参数化查询与输入校验安全处理，无绕过、无 SQL 泄漏、无删表影响；
   - 验证非管理员访问/修改 `/api/v1/admin/settings` 返回 `403`；
   - 验证管理员禁用账号后，目标旧会话立即在 `/api/v1/auth/me` 与 `/api/v1/paths` 失效，且重登返回 `403 ACCOUNT_DISABLED`；
   - 验证禁用账号与修改系统参数同步写入 `audit_events`，管理员可按北京时间窗与 `action` 查核 `actorName`、`target`、`before`、`after` 及 `reason`，审计正文不含口令或会话令牌；
   - 验证 HTTPS 上下文下返回 HSTS、`nosniff`、`SAMEORIGIN`、`same-origin`、`private, no-store` 与 `HttpOnly; SameSite=strict; Secure` Cookie，跨源 `Origin` 被 `ApiBoundary` 返回 `403 ORIGIN_DENIED`；验证连续两次执行 `migrate()` 严格幂等。
5. **迭代一 / 迭代二备份、校验、新路径恢复与 FTS5 重建**：
   - 分别构造迭代一（001～005）与完整迭代二（001～011）合成库，完成 `daily` → `verify` → 跨迭代拒绝检查 → `rehearse` 新路径恢复，验证作答数、当前排期、历史引用与原件完整一致，FTS5 重建通过 `integrity-check` 且已下架版本词条零命中、生效版本精准命中。

## 3. 串行实测结果（P2 并发交卷、本机 TLS/HTTPS、两轮恢复 CLI 与 3 分钟实时可用性）

以下实测均在无并行负载、显式离线（`MP_REMOTE_ENABLED=0`）条件下于本机（Apple M4 Pro 12 核 / 24 GB 内存，macOS 26.5.1 arm64，Python 3.11.15，SQLite 3.53.1，Chrome 159.0.8154.113，Node v24.22.0）串行完成，完整脱敏原始数据见 [p2-pilot.json](p2-pilot.json)、[p2-scale.json](p2-scale.json) 与 [ops-summary.json](ops-summary.json)。

### 3.1 P2 并发交卷实测（试点 100/10 与推广 300/30）

受测应用与前端构建基线提交 `d3439061f2ae92deb7cc850eb009ff3b6aeb2cc7`，单进程回环 HTTP，每个提交者占独立 Chrome 页面、闲置账号保持登录会话且整组前后验权核对；计时从可信点击起至预期正误反馈渲染至下一动画帧（单次上限 1,500 ms）。

~~~sh
MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.client --scenario pilot --out .local/p2-pilot.json
MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.client --scenario scale --out .local/p2-scale.json
~~~

| 档位 | 在线 / 同交 | 预热（轮×人 / 最大） | 正式样本数 | P95（ms） | 最大值（ms） | 失败 / 超时 / 迟到 / 降级 | 并发重叠（`spreadMs` / `overlapMs`） | 会话与落库核对 |
| --- | --- | --- | ---: | ---: | ---: | --- | --- | --- |
| **试点（`pilot`）** | 100 / 10（90 闲置） | 5×10（50/50，最大 192.9 ms） | **100**（10 轮） | **159.4** | **161.4** | 0 / 0 / 0 / 0 | 2.4～4.2 ms / 25.1～39.8 ms（10/10 并发有效） | `before=100, after=100, latestSchedules=10, database.ok=true` |
| **推广（`scale`）** | 300 / 30（270 闲置） | 5×30（150/150，最大 825.9 ms） | **300**（10 轮） | **625.5** | **925.9** | 0 / 0 / 0 / 0 | 17.7～26.6 ms / 30.6～62.9 ms（10/10 并发有效） | `before=300, after=300, latestSchedules=30, database.ok=true` |

- 回环网络传输核对均通过：`pilot` RTT 1.63～2.69 ms（上行 4,751 Mbit/s、下行 6,981 Mbit/s）；`scale` RTT 1.75～2.64 ms（上行 4,827 Mbit/s、下行 5,996 Mbit/s）。
- 同标识并发重发去重与写入失败回滚已作为独立故障测试在 §2.1 第 3 条验证，未混入正常负载样本。

### 3.2 本机真实 TLS/HTTPS、两轮恢复 CLI、容量实测与 3 分钟实时可用性观测

1. **本机 TLS/HTTPS 实测**：使用 OpenSSL 生成临时自签证书并通过 `uvicorn --ssl-keyfile --ssl-certfile` 真实启用 HTTPS 回环服务，`httpx` 校验证书握手为 **`TLSv1.3`**（`TLS_AES_256_GCM_SHA384`）；`GET /api/v1/health` 返回 200，`GET /api/v1/session` 下发带 **`Secure` + `HttpOnly` + `SameSite=strict`** 属性的会话 Cookie（应用实际下发更严格的 `SameSite=Strict`，因此 [ops-summary.json](ops-summary.json) 中 `sessionCookieHasSameSiteLax` 为 `false` 属预期，真实属性为 `Secure; HttpOnly; SameSite=strict`）；伪造 `Origin: https://evil.example` 的状态变更请求返回 **`403`** 拦截；真实完成注册、建路径、自建题卡、提交判分与退出全流程。注：本机自签证书仅验证应用与 TLS 传输兼容，尚未在目标 Linux 主机使用 Nginx + 公网 CA 证书部署。
2. **迭代一 / 迭代二备份与新路径恢复 CLI 演练**：
   - **迭代一（5 迁移 `001`～`005`）**：经 `deploy.backup daily` → `verify` → `deploy.recovery --iteration 1` 恢复至新路径，核验 `answers=1`、`scheduled=1`、`tutor_citations=1`、`document_versions=2`、`version_originals=2` 与三组指纹全一致；FTS5 重建后旧版归档词命中 **0**、生效版命中 **1**（`activeOnly: true`）。
   - **迭代二（11 迁移 `001`～`011`，基于 `tools.rehearsal.generate` 合成教学班 + 真实文档换版）**：经 `deploy.backup daily` → `verify` → `deploy.recovery --iteration 2` 恢复至新路径，核验 `answers=24`、`scheduled=18`、`accounts=9`、`audit_events=34`、`mistakes=6`、`mistake_rounds=13`、`document_versions=5` 与三组指纹全一致；FTS5 重建后下架旧版词命中 **0**、新生效版命中 **1**（`activeOnly: true`）。
3. **合成教学班库容量实测**：对完整迭代二合成演练库执行 `deploy.capacity.inspect_database`，实测占用 **1,065,184 字节**（约 1.0652 MB，含 main 999,424 B + WAL 32,992 B + SHM 32,768 B，244 页、0 空闲页），3 份讲义原件均值 1,044.67 B、10 段正文均值 76.4 B，与表 4-2 十进制公式核算（试点 17.55 GB / 三年 307.32 GB）一并记入 [ops-summary.json](ops-summary.json)。
4. **3 分钟真实北京时间可用性探针观测窗口**：对运行中的本地 HTTPS 实例执行 `deploy.availability init-probe-account` 后，以真实 60 秒间隔运行 `deploy.availability run --minutes 3 --interval-seconds 60`，覆盖北京时间 **`2026-12-28T19:08+08:00` 至 `2026-12-28T19:10+08:00`** 连续 3 个分钟槽：
   - 逐分钟实测：19:08（100.44 ms，HTTP 200，OK）、19:09（26.84 ms，HTTP 200，OK）、19:10（28.08 ms，HTTP 200，OK）。
   - 窗口汇总：`observedMinutes=3`、`succeededMinutes=3`、`failedMinutes=0`、`missedMinutes=0`、`timeoutMinutes=0`、`observedAvailabilityPct=100.0%`、`maxLatencyMs=100.44 ms`、`p95LatencyMs=100.44 ms`，且强制输出 **`annualTargetPct=99.0`、`certifiesAnnualTarget=false`**。
   - 同步以 4 分钟含 1 次漏测 + 1 次超时的对照账本复核 `summarize`：`observedMinutes=4`、`succeededMinutes=2`、`missedMinutes=1`、`timeoutMinutes=1`、`failedMinutes=2`、`observedAvailabilityPct=50.0%`、`certifiesAnnualTarget=false`。

## 4. 架构与环境差异声明

1. **拓扑差异**：V3.3 §5.1 迭代二目标参考拓扑为“应用组（≥ 8 核 16 GB）+ 数据检索组（≥ 8 核 16 GB）”，试点在线存储 ≥ 50 GB、推广 ≥ 400 GB；当前仓库实际交付为**单写实例 SQLite WAL 模块化单体**（本地持久化卷，禁止跨主机挂载数据库文件）。该差异已在 [deploy/README.md](../../../deploy/README.md) 显式单列，当前已完成 P2 两档本机实测，并结合 DEV-015 的 P3 全量本机实测在 M5 阶段验收汇总评估承载上限。
2. **宿主机差异**：本次自动化测试执行于 macOS 开发机，Linux `systemd` 单元（`masterypath.service`、`masterypath-backup.timer`、`masterypath-probe.timer`）与 Nginx HTTPS 配置已按 Linux 基线交付模板，尚未在目标 Linux 宿主机激活系统定时任务或部署正式 CA 证书。
3. **可用率口径差异**：任何多分钟或数日短期观测窗口均不能替代全年 525,600 / 527,040 分钟的年度 SLA 统计；年度 99% 可用率仅能在持续上线运行并长期留存 `deploy.availability` 账本后核算。
