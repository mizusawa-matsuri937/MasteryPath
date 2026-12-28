# DEV-014 · 部署手册、HTTPS 基线、容量核对、可用性探针与故障恢复验证记录（草稿）

2026-12-28，关联 [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14)，覆盖 T-AUTH、T-CLASS、T-HW、T-REV、T-STAT、T-QA 与 P2（部署、权限安全、故障隔离、容量核对、备份恢复及每分钟可用性监测口径）。本记录为 `part2` 实施 Agent 在独立分支 `feature/dev-014-ops` 完成的工程交付与离线自测记录；重型并发压测与跨模块实服演练由主集成串行执行后回填。

## 1. 基线与交付物

- **代码基线**：以 M4 主线合并提交 `d343906` 为起点，在 `feature/dev-014-ops` 分支实施。
- **测试环境**：macOS 26.5.1 arm64、Python 3.11.15、SQLite 3.53.1、FastAPI 0.169.1、httpx 0.29.0、pytest 9.2.0。复用仓库既有 Python 环境，未新增或修改依赖锁文件；未调用真实 DeepSeek API，未读取 `.local/evaluation.sqlite3` 或任何凭据文件，未启动 Chrome、本地模型或真实微信平台。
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
| M5 运维/安全/故障/容量/可用性 + 备份与两轮恢复回归 | `PYTHONPATH=. .venv/bin/python -m pytest -q tests/deploy/test_m5_ops.py tests/server/test_backup.py tests/server/reports/test_recovery.py` | **16 项全部通过**（`test_m5_ops.py` 11 项、`test_backup.py` 3 项、`test_recovery.py` 2 项），退出 0，无跳过、无警告 |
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
   - 验证连续 3 轮 100% 全部成功窗口下，仍强制输出 `"annualTargetPct": 99.0`、`"certifiesAnnualTarget": false` 及短期窗口不可宣称年度达标的口径提示。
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

## 3. 待主集成串行执行并回填实测数据

以下重型负载与实机/实服联调项按 M5 并行分工约定保留给主集成串行执行，**本阶段严禁虚构结果**：

| 待补测项目 | 对应要求与执行入口 | 当前状态 |
| --- | --- | --- |
| **P2 试点并发交卷实测（100 在线 / 10 同交）** | `.venv/bin/python -m tools.performance.client --scenario pilot --out .local/p2-pilot.json`（预热 5 轮、正式 10 轮，点击至反馈可见 ≤ 1.5 秒；详参 [P1/P2 说明](../../../tools/performance/client/README.md)） | **待主集成串行执行并回填实测数据** |
| **P2 推广并发交卷实测（300 在线 / 30 同交）** | `.venv/bin/python -m tools.performance.client --scenario scale --out .local/p2-scale.json`（预热 5 轮、正式 10 轮，点击至反馈可见 ≤ 1.5 秒） | **待主集成串行执行并回填实测数据** |
| **本机 TLS/HTTPS 反向代理实测** | 启动本机 Nginx/TLS 终端（对照 `deploy/nginx-https.conf.example`）与 Uvicorn `--proxy-headers`，实测 TLS 1.2/1.3、HSTS、`Secure` Cookie、同源校验及 SSE 导师流不缓冲 | **待主集成串行执行并回填实测数据** |
| **多分钟实测可用性观测窗口** | 对运行中的本地实例执行 `.venv/bin/python -m deploy.availability run --minutes <N> --interval-seconds 60` 并输出 `summarize` 摘要（仅记录短期实测窗口，不宣称年度 99% 达标） | **待主集成串行执行并回填实测数据** |
| **独立洁净环境部署与恢复演练** | 在全新隔离目录执行 `make setup && make build`、两次 `make migrate`、重启复核，并运行 `deploy.backup` / `deploy.recovery --iteration 1|2` 独立命令行演练 | **待主集成串行执行并回填实测数据** |

## 4. 架构与环境差异声明

1. **拓扑差异**：V3.3 §5.1 迭代二目标参考拓扑为“应用组（≥ 8 核 16 GB）+ 数据检索组（≥ 8 核 16 GB）”，试点在线存储 ≥ 50 GB、推广 ≥ 400 GB；当前仓库实际交付为**单写实例 SQLite WAL 模块化单体**（本地持久化卷，禁止跨主机挂载数据库文件）。该差异已在 [deploy/README.md](../../../deploy/README.md) 显式单列，实际承载上限待主集成完成 P2/P3 实测后共同评估。
2. **宿主机差异**：本次自动化测试执行于 macOS 开发机，Linux `systemd` 单元（`masterypath.service`、`masterypath-backup.timer`、`masterypath-probe.timer`）与 Nginx HTTPS 配置已按 Linux 基线交付模板，尚未在目标 Linux 宿主机激活系统定时任务或部署正式 CA 证书。
3. **可用率口径差异**：任何多分钟或数日短期观测窗口均不能替代全年 525,600 / 527,040 分钟的年度 SLA 统计；年度 99% 可用率仅能在持续上线运行并长期留存 `deploy.availability` 账本后核算。
