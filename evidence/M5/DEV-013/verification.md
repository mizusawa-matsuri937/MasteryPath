# DEV-013 · 用户端交付文档、打包校验与全流程验收记录

2026-12-28 · [Issue #13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13) · 实施 `part1` · 复核 `part2` · 覆盖 T-PATH～T-QA、V3.3 全部 21 个用例与 P1 指标。

> **状态说明**：本记录包含 DEV-013 交付文档、S1～S7 架构与表约束核对、三人答辩演示脚本、干净源代码打包校验工具（`tools/package_delivery.py`）离线自测，以及在基线候选 `d343906` 上串行完成的 **P1 真实 Chrome 常规操作计时实测（3 项各预热 5 次、正式 30 次）**。最终三包合入后的统一候选干净目录全量复跑结果由 M5 阶段验收 [acceptance.md](../acceptance.md) 汇总记录。

## 1. 基线与交付物清单

- **开发基线**：M4 主线合入提交 `d343906`（`Merge pull request #32 from mizusawa-matsuri937/integration/m4`），在独立工作树分支 `feature/dev-013-delivery` 实施。
- **本工作包新增 / 更新文件**：
  - [docs/user-manual.md](../../../docs/user-manual.md)：安装要求、一键与分步启动、六步新手路径、四类教学角色与访客可见范围与权限边界、微信小程序体验/跨端配对与降级手册。
  - [docs/architecture-s1-s7.md](../../../docs/architecture-s1-s7.md)：S1～S7 子系统代码映射、六条跨子系统调用流、提供方接口契约、关键写事务与原子回滚机制、全部 11 个 SQLite 迁移（`001`～`011`）主键/外键/唯一约束/触发器与防重隔离反例。
  - [docs/defense.md](../../../docs/defense.md)：三人（`part1` / `part2` / `part3`）答辩分工与窗口角色切换脚本、21 个用例与 10 组场景映射、本地受控演示包截图与 PDF 样例索引、未验证项与问答清单。
  - [tools/package_delivery.py](../../../tools/package_delivery.py) 与 [tests/tools/test_package_delivery.py](../../../tests/tools/test_package_delivery.py)：基于 `git archive` 的干净源代码打包、防 ZipSlip/路径穿越/符号链接安全解压，统一由宿主可信代码执行 `check_public.py --archive` 与文档链接/规格静态核查（绝不执行归档内未受信任脚本），输出脱敏 JSON 报告并支持原子写入 `--report`。
  - [p1-measured.json](p1-measured.json)：`d343906` 基线上串行实测 P1 三项各 30 次的完整逐次脱敏数据。
  - [docs/decisions.md](../../../docs/decisions.md)（仅更新 `### DEV-013` 小节）。

## 2. V3.3 全部 21 个用例（UC-01～UC-15）逐项映射

| 用例编号 | 用例名称 | 子系统 | 手册 / 演示文档覆盖 | 既有阶段验收与自动化证据 | 当前核验口径 |
| --- | --- | --- | --- | --- | --- |
| **UC-01** | 创建学习路径 | S1 | [手册 §2](../../../docs/user-manual.md) · [演示 §2 第一段](../../../docs/defense.md) | [M1 验收](../../M1/acceptance.md)、[DEV-001](../../M1/DEV-001/verification.md)、[DEV-002](../../M1/DEV-002/verification.md) | M1～M4 已实测回归；干净解压端到端待串行复跑 |
| **UC-02** | 生成与修订知识地图 | S1 | [手册 §2](../../../docs/user-manual.md) · [演示 §2](../../../docs/defense.md) | [M1 验收](../../M1/acceptance.md)、[M2 验收](../../M2/acceptance.md)、[DEV-004](../../M2/DEV-004/verification.md)、[DEV-006](../../M2/DEV-006/verification.md) | 手工编辑与草稿差异已在 M1～M3 实测；P5 满 20 轮受额度限制未跑 |
| **UC-03** | 向导师提问 | S2 | [手册 §2](../../../docs/user-manual.md) · [演示 §2 第三段](../../../docs/defense.md) | [M2 验收](../../M2/acceptance.md)、[M3 验收](../../M3/acceptance.md)、[DEV-006](../../M2/DEV-006/verification.md) | 离线降级与受限过滤已实测；DeepSeek 仅完成探针样本 |
| **UC-04** | 完成题卡并查看反馈 | S2 | [手册 §2](../../../docs/user-manual.md) · [架构 §4](../../../docs/architecture-s1-s7.md) | [M2 验收](../../M2/acceptance.md)、[DEV-005](../../M2/DEV-005/verification.md)、[M4 验收](../../M4/acceptance.md) | 统一判分、幂等重发、事务回滚与跨端一致性已实测 |
| **UC-05** | 完成教练练习（含 UC-06） | S3 | [手册 §2](../../../docs/user-manual.md) · [架构 §2 F1](../../../docs/architecture-s1-s7.md) | [M2 验收](../../M2/acceptance.md)、[DEV-006](../../M2/DEV-006/verification.md) | 状态机、末步三错与补观察已实测；P5 满 20 轮受额度限制未跑 |
| **UC-07** | 管理学习资料 | S4 | [手册 §2](../../../docs/user-manual.md) · [架构 §5.1–5.2](../../../docs/architecture-s1-s7.md) | [M1 验收](../../M1/acceptance.md)、[DEV-003](../../M1/DEV-003/verification.md)、[DEV-009](../../M3/DEV-009/verification.md) | 上传、替换、扫描件确认、下架与重启补建已实测 |
| **UC-08** | 查阅回答依据 | S4 | [手册 §2](../../../docs/user-manual.md) · [演示 §2 第三段](../../../docs/defense.md) | [M1 验收](../../M1/acceptance.md)、[M2 验收](../../M2/acceptance.md)、[M3 验收](../../M3/acceptance.md) | v1 第 8 页旧引文与 v3 第 10 页新检索、失权隐藏已实测 |
| **UC-10** | 查看并完成到期复习 | S5 | [手册 §2 & §4](../../../docs/user-manual.md) · [演示 §2 第一段](../../../docs/defense.md) | [M2 验收](../../M2/acceptance.md)、[DEV-010](../../M4/DEV-010/verification.md)、[M4 验收](../../M4/acceptance.md) | Web 与微信开发者工具 10 分钟到期前后已实测；真实微信模板推送未验证 |
| **UC-11A** | 查看个人报告 | S5 | [手册 §3.2](../../../docs/user-manual.md) · [演示 §4](../../../docs/defense.md) | [DEV-011](../../M4/DEV-011/verification.md)、[M4 验收](../../M4/acceptance.md) | 个人统计、4 组复习历史与中文 PDF 导出已实测 |
| **UC-11B** | 查看班级报告 | S5 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §2 F3](../../../docs/architecture-s1-s7.md) | [DEV-011](../../M4/DEV-011/verification.md)、[M4 验收](../../M4/acceptance.md) | 先验权、5 人隐藏、6 人披露与 224 组差额防反推已实测 |
| **UC-12A** | 注册与登录 | S6 | [手册 §2.7 & §4.3](../../../docs/user-manual.md) | [DEV-008](../../M3/DEV-008/verification.md)、[DEV-010](../../M4/DEV-010/verification.md) | Web 密码、旧空间显式认领与开发者工具测试号 `code2Session` 已实测；真机未验证 |
| **UC-12B** | 申请教师资格 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §5.6](../../../docs/architecture-s1-s7.md) | [DEV-007](../../M3/DEV-007/verification.md)、[DEV-008](../../M3/DEV-008/verification.md) | 单待审约束、证明上传与驳回补交已实测 |
| **UC-12C** | 审核教师资格 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [演示 §2 第二段](../../../docs/defense.md) | [DEV-008](../../M3/DEV-008/verification.md)、[M3 验收](../../M3/acceptance.md) | 审批同事务写通知与审计、禁自审已实测 |
| **UC-12D** | 管理账号状态 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §5.6](../../../docs/architecture-s1-s7.md) | [DEV-008](../../M3/DEV-008/verification.md)、[M3 验收](../../M3/acceptance.md) | 5 次锁 15 分钟、禁用/恢复/重置密码独立性已实测 |
| **UC-12E** | 配置系统参数 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §5.7](../../../docs/architecture-s1-s7.md) | [DEV-008](../../M3/DEV-008/verification.md)、[M3 验收](../../M3/acceptance.md) | 7 项参数校验、各自生效时点与修订审计已实测 |
| **UC-13A** | 建课与授权 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [演示 §2 第二段](../../../docs/defense.md) | [DEV-008](../../M3/DEV-008/verification.md)、[M3 验收](../../M3/acceptance.md) | 资质校验、建班、6 位邀请码重置与助教按班授撤已实测 |
| **UC-13B** | 加入课程 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §5.6](../../../docs/architecture-s1-s7.md) | [DEV-007](../../M3/DEV-007/verification.md)、[DEV-008](../../M3/DEV-008/verification.md) | 预览确认、重复入班幂等、旧码失效与退班已实测 |
| **UC-13C** | 维护目录与题库 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §5.8](../../../docs/architecture-s1-s7.md) | [DEV-009](../../M3/DEV-009/verification.md)、[M3 验收](../../M3/acceptance.md) | 三级目录、Excel 预检错行整批撤销与不可变题版已实测 |
| **UC-13D** | 发布与延期作业 | S6 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §2 F5](../../../docs/architecture-s1-s7.md) | [DEV-009](../../M3/DEV-009/verification.md)、[M3 验收](../../M3/acceptance.md)、[M4 验收](../../M4/acceptance.md) | 提示模式、延期审计同事务、全入口 BR-13 与只读截止已实测 |
| **UC-14** | 整理错题 | S7 | [手册 §3.2 & §4.5](../../../docs/user-manual.md) · [架构 §5.11](../../../docs/architecture-s1-s7.md) | [DEV-012](../../M4/DEV-012/verification.md)、[M4 验收](../../M4/acceptance.md) | 多源带入、OCR 超时转手输、修订历史与删除保排期已实测；实体摄像头未验证 |
| **UC-15** | 练习同类题 | S7 | [手册 §3.2](../../../docs/user-manual.md) · [架构 §2 F4](../../../docs/architecture-s1-s7.md) | [DEV-012](../../M4/DEV-012/verification.md)、[M4 验收](../../M4/acceptance.md) | 教师题优先、双轮独立求解过滤（替身）与同事务轮次结转已实测；教师题集抽检未验证 |

## 3. 10 组验收场景（T-PATH～T-QA）逐项映射

| 场景编号 | 对应规格与核心观察点 | 既有回归与测试入口 | M5 DEV-013 状态 |
| --- | --- | --- | --- |
| **T-PATH** | 空空间建路径、取消不写、停用撤排期保历史 | [M1 验收](../../M1/acceptance.md)、[M2 验收](../../M2/acceptance.md)、`tools/smoke_space.py`、`web/e2e/live/` | 历史阶段已实测；干净目录复跑待串行执行 |
| **T-REF** | 旧第 8 页与新第 10 页并存、断向量原范围回退、失权隐藏 | [M1 验收](../../M1/acceptance.md)、[M2 验收](../../M2/acceptance.md)、[M3 验收](../../M3/acceptance.md)、`tests/learning/probe.py` | 历史阶段已实测；大库 P3 由 DEV-015 串行验证 |
| **T-REV** | 19:00 错答 0.70→0.60、19:09 无项、19:10 仅本人一项、重发幂等与回滚 | [M2 验收](../../M2/acceptance.md)、[DEV-010](../../M4/DEV-010/verification.md)、`tests/integration/test_m4_resilience.py` | 已通过可控时钟与开发者工具 10 分钟对照实测 |
| **T-COACH** | 第 12 步末步出题恰好第 3 次连错，先保存后停止无第 13 步 | [M2 验收](../../M2/acceptance.md)、[DEV-006](../../M2/DEV-006/verification.md)、`tests/learning/coach/` | 历史阶段已实测（控制动作+真实存储） |
| **T-STAT** | 4 人隐藏、5 人可见、排缺测含零分、4 组复习历史与差额保护 | [DEV-011](../../M4/DEV-011/verification.md)、[M4 验收](../../M4/acceptance.md)、`tests/server/reports/` | 已实测（含 6 人主班 vs 4 人研讨班截图与 PDF 样例） |
| **T-AUTH** | 禁用超 15 分钟仍拦截登录/旧会话、非管理员改参数被拒、微信同受限 | [DEV-008](../../M3/DEV-008/verification.md)、[DEV-010](../../M4/DEV-010/verification.md)、`tests/server/wechat/` | 已实测（Web 实服与微信离线/开发者工具换证） |
| **T-CLASS** | 旧邀请码失效、甲班助教禁导乙班题库、错行整批撤销 | [DEV-008](../../M3/DEV-008/verification.md)、[DEV-009](../../M3/DEV-009/verification.md)、`tests/integration/test_courses.py` | 已实测，并在答辩剧本 W2/W3 预置现场对照 |
| **T-HW** | 周三 19:50 延至周四 20:00、原截止后受限、新截止只读、全入口复测 | [DEV-009](../../M3/DEV-009/verification.md)、[M3 验收](../../M3/acceptance.md)、[M4 验收](../../M4/acceptance.md) | 已实测（含小程序延期作业受限反馈） |
| **T-ERR** | OCR 失败手输、重访不覆盖更正稿、两轮冲突不展示、写失败整体回滚 | [DEV-012](../../M4/DEV-012/verification.md)、`tests/learning/mistakes/`、`tests/integration/test_m4_resilience.py` | 已实测（含作答/进度/排期/错题轮次等关联写表回滚快照断言）；实拍摄像头未验证 |
| **T-QA** | 计时（P1～P6）、授权、降级、备份恢复与干净解压复现分开核验 | `tools/package_delivery.py`、`evidence/M5/DEV-013` + DEV-014 + DEV-015 | P1 正式计时（30×3）与打包安全校验均已通过；统一候选全量解压启动由 M5 集成复验 |

## 4. 既有阶段回归证据索引

| 里程碑 | 阶段验收记录 | 关联工作包记录 | 关键回归摘要（同一候选） |
| --- | --- | --- | --- |
| **M1** | [evidence/M1/acceptance.md](../../M1/acceptance.md) | [DEV-001](../../M1/DEV-001/verification.md) · [DEV-002](../../M1/DEV-002/verification.md) · [DEV-003](../../M1/DEV-003/verification.md) | 候选 `b0a09e9`，Python 131、Web 17、Chrome E2E 8 项，Ubuntu CI 通过 |
| **M2** | [evidence/M2/acceptance.md](../../M2/acceptance.md) | [DEV-004](../../M2/DEV-004/verification.md) · [DEV-005](../../M2/DEV-005/verification.md) · [DEV-006](../../M2/DEV-006/verification.md) | 候选 `92da8da`，Python 276、Web 51、Chrome 20 项，含备份恢复与 19:10 边界 |
| **M3** | [evidence/M3/acceptance.md](../../M3/acceptance.md) | [DEV-007](../../M3/DEV-007/verification.md) · [DEV-008](../../M3/DEV-008/verification.md) · [DEV-009](../../M3/DEV-009/verification.md) | 候选 `9975861`，Python 505、Web 94、四角色 87 次业务请求与 M2 升级通过 |
| **M4** | [evidence/M4/acceptance.md](../../M4/acceptance.md) | [DEV-010](../../M4/DEV-010/verification.md) · [DEV-011](../../M4/DEV-011/verification.md) · [DEV-012](../../M4/DEV-012/verification.md) | 候选 `a944b1a`，Python 692、Web 149、Node 54、Chrome 29 项与开发者工具真实换证通过 |

## 5. 本工作包自测与静态校验结果

在工作树分支 `feature/dev-013-delivery` 执行以下轻量校验（不触碰真实模型、密钥或重型浏览器）：

| 检查项 | 执行命令（逻辑等效） | 实际结果 |
| --- | --- | --- |
| 打包校验脚本单元测试 | `PYTHONPATH=. .venv/bin/python -m pytest -q tests/tools/test_package_delivery.py` | 退出 0，`15 passed`（覆盖 `.tar.gz`/`.zip` 导出校验、仓内路径拒写、ZipSlip/符号链接/硬链/FIFO/重复路径拦截、篡改内部校验脚本不执行且由宿主可信检查器检出、`--report` 目录拒写/异常脱敏与原子覆盖、私密目录与损坏归档检测、自定义 ref 与 `--verify-only`） |
| 公开交付隐私与路径扫描 | `python3 tools/check_public.py` | 退出 0，扫描全部 555 个跟踪交付文件，发现 0 项需处理 |
| 文档本地链接、锚点与规格校验 | `python3 tools/check.py` | 退出 0，359 处本地引用与标题锚点全部可定位；21 个用例、10 组验收、15 项任务分工及 M1 样例核对通过 |
| 代码静态规范检查（Ruff） | `.venv/bin/python -m ruff check server learning contracts tests deploy tools --extend-select E9,F63,F7,F82` | 退出 0，`All checks passed!` |
| CLI 实测导出并校验 `.tar.gz`（至临时目录后清理） | `python3 tools/package_delivery.py --output <临时目录>/masterypath-src.tar.gz --verify` | 退出 0，输出 JSON `ok: true`，`safeExtract` / `hygiene`（0 符号链接、0 私密目录）/ 宿主可信 `checkPublic`（555 文件 0 项）/ 宿主可信 `checkRepo`（359 处本地引用）全通过，JSON 不含开发机绝对路径 |

## 6. P1 浏览器常规操作计时实测

在无并行负载条件下串行执行接线自检与 P1 正式计时（受测应用与前端构建基线提交 `d3439061f2ae92deb7cc850eb009ff3b6aeb2cc7`，Apple M4 Pro 12 核 / 24 GB 内存，macOS 26.5.1 arm64，Chrome 159.0.8154.113，Node v24.22.0，Playwright 1.66.1，Python 3.11.15，SQLite 3.53.1，单进程回环 HTTP，`MP_REMOTE_ENABLED=0`，无付费模型调用）。完整逐次脱敏数据见 [p1-measured.json](p1-measured.json)。

~~~sh
MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.client --scenario smoke --out .local/client-smoke.json
MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.client --scenario p1 --out .local/p1.json
~~~

- **回环传输核对**（`transport.ok: true`）：5 次健康检查往返时延 1.78～3.15 ms（≤ 50 ms），1 MB 上行有效吞吐 4,197.2 Mbit/s，下行 6,679.7 Mbit/s（均 ≥ 20 Mbit/s）。本机回环仅说明开发机单进程表现，不代表公网 HTTPS、双机部署或其他浏览器适配。
- **接线自检（`smoke`）**：退出 0，`map` 44.7 ms、`card` 25.1 ms、`reviews` 45.0 ms、`submit` 45.4 ms（标记 `diagnosticOnly: true`，不计入 P1 正式分母）。
- **P1 正式实测结果**（单次上限 1,500 ms，每项预热 5 次均无失败，正式各 30 次全部计入分母，点击可信事件至下一动画帧可操作确认）：

| P1 场景 | 预热（成功/总数） | 正式样本数 | P95（ms） | 最大值（ms） | 失败 / 超时 / 迟到 / 降级 | 本地样本结论 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| 首页进入个人路径地图至知识点可操作（`map`） | 5 / 5（最大 51.9 ms） | 30 | **46.9** | **46.9** | 0 / 0 / 0 / 0 | 通过（≤ 1,500 ms） |
| 练习记录打开待答题卡至可编辑答案框可见（`card`） | 5 / 5（最大 28.9 ms） | 30 | **29.3** | **29.6** | 0 / 0 / 0 / 0 | 通过（≤ 1,500 ms） |
| 待复习清单刷新至新「开始复习」可点击（`reviews`） | 5 / 5（最大 46.0 ms） | 30 | **45.9** | **46.0** | 0 / 0 / 0 / 0 | 通过（≤ 1,500 ms） |

## 7. 干净目录打包校验与集成复现衔接

- **本工作包已完成**：`tools/package_delivery.py --output <临时目录>/masterypath-dev013.tar.gz --verify` 退出 0，验证 `git archive` 导出 555 个跟踪文件、安全解压零符号链接与零路径穿越、宿主可信 `tools/check_public.py --archive` 0 违规、宿主可信文档链接与规格校验 359 处本地引用全通过。
- **M5 统一候选全量复现**：三组工作包合入 `integration/m5` 后，由集成负责人在同一最终候选提交上执行干净解压、`make build` / 两次 `make migrate` / `make test` 及离线演练启动复现，并将最终提交号、命令与结果统一写入 [M5 阶段验收](../acceptance.md)。

## 8. 仍未验证项与交接说明

- **未验证项**（详见[答辩演示与问题清单 §5](../../../docs/defense.md)）：真实 iOS/Android 真机、物理摄像头拍照与扫码、真实微信一次性订阅模板下发、生产公网 HTTPS 合法域名部署、真实教师题集人工抽检签收、DeepSeek 受额度限制未跑满的 P4/P5 20 轮计时，以及双机 8 核/16 GB 目标拓扑与年度 99% 可用率长期观测。
- **交接给 M5 集成与复核方（part2）**：所有公开文档均经 `tools/check.py` 校验本地相对路径与标题锚点，经 `tools/check_public.py` 校验无开发机绝对路径、无密钥、无私密文件；P1 正式实测数据已回填至本文件第 6 节与 [p1-measured.json](p1-measured.json)，仅待三包合入 `integration/m5` 后由集成负责人对统一候选执行干净目录全量解压启动复跑，并与 DEV-014、DEV-015 汇总写入 `evidence/M5/acceptance.md`。
