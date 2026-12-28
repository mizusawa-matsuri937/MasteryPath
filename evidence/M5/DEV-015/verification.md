# DEV-015 · AI 质量治理、服务降级与评测验证记录（草稿）

2026-12-28，[Issue 15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15)，实施 `part3`（复核 `part1`）。覆盖 T-REF、T-COACH、T-ERR、T-QA、BR-08、BR-09、BR-13、V3.3 表 5-1 外部故障降级，以及 P3～P6 评测口径与交接。基线提交 `d343906`（M4 合入主线）。本阶段由 part3 实施 Agent 在独立工作树完成离线综合验证与文档治理，不代表教师签收或线上真实模型性能达标。

## 环境与边界声明

- **受测环境**：macOS 26.5.1 arm64，Python 3.11.15，SQLite 3.53.1。复用项目锁定依赖，全程设置 `MP_REMOTE_ENABLED=0`，使用无权重 512 维词元向量（`local:word-cjk2-512-v1`）与 SQLite FTS5，未下载或启动任何本地大模型权重。
- **DeepSeek 21/21 额度未动用**：仓库外本机计数库 `.local/evaluation.sqlite3` 锁定为 **21 / 21** 上限。本次 DEV-015 并行实施期间**零次**调用真实 DeepSeek API，未读取或修改密钥文件与真实计数库，未发送真实微信消息。额度锁验证完全在 `pytest` 临时目录内针对隔离 SQLite 文件执行。
- **并行与串行分工**：按 M5 协作安排，本次并行阶段仅运行轻量集成测试与静态/交付检查；P3 全量（1 万份 × 50 段）、P6 浏览器 OCR（20 张题图）以及 P4/P5 离线浏览器工具自检统一留待 M5 主集成在同一候选提交上串行执行并回填实测数据。

## 已执行的验证命令与结果

以下复跑命令均在工作树根目录执行（示例用仓库约定 `.venv/bin/python` 表示项目虚拟环境）：

~~~sh
MP_REMOTE_ENABLED=0 PYTHONPATH=. .venv/bin/python -m pytest -q tests/integration/test_m5_quality_degradation.py tests/integration/test_m4_resilience.py
python3 tools/check_public.py
python3 tools/check.py
.venv/bin/python -m ruff check server learning contracts tests deploy tools --extend-select E9,F63,F7,F82
~~~

| 检查项 | 退出码 | 实测摘要 |
| --- | ---: | --- |
| `pytest` 质量治理与降级综合回归 | 0 | 7 项全部通过（新增 [test_m5_quality_degradation.py](../../../tests/integration/test_m5_quality_degradation.py) 6 项 + [test_m4_resilience.py](../../../tests/integration/test_m4_resilience.py) 1 项），全部运行于真实 FastAPI 生产装配与临时 SQLite |
| `tools/check_public.py` 公开交付物扫描 | 0 | 0 项违规（无开发机绝对路径、无密钥/令牌、无受限文件类型） |
| `tools/check.py` 文档与契约一致性检查 | 0 | 全部本地链接及锚点、21 用例、10 验收场景、15 工作包与 M1 样例检查通过 |
| `ruff check` 代码静态检查 | 0 | `All checks passed!`（零语法与 lint 告警） |

## 质量治理与降级集成测试明细

下表汇总 [test_m5_quality_degradation.py](../../../tests/integration/test_m5_quality_degradation.py) 在全离线生产路由上核验的技术机制与故障降级场景（使用隔离测试替身注入外部响应与故障，真实业务逻辑、权限、事务与数据库均走生产代码）：

| 测试用例 | 对应场景 | 核验要点与实测结果 |
| --- | --- | --- |
| `test_tutor_empty_retrieval_and_fabricated_marker_filtering` | T-REF、T-QA、BR-08 | 资料库无命中时返回 `retrieval == "EMPTY"`，通用回答标注「资料库中未找到相关内容」与「未引用资料」，强行夹带的 `[1][2]` 被滤除且零虚构引用；真实 PDF 命中后混入 `[1][2][99]`，仅保留真实绑定的 `[1]`（可定位至原版本第 8 页），仅含虚构标号 `[7][99]` 时过滤后零引用并提示未引用资料 |
| `test_vector_outage_and_timeout_degrade_to_scoped_keyword_and_retriever_fault` | T-REF、T-QA、BR-08 | 双班 + 换版（v1 历史 / v2 生效）+ 已下架文档；编码器不可用与真实超过 2 秒超时（实测耗时 ≥1.95s）均在同一授权版本范围自动降级 `method == "KEYWORD"`，只命中甲班生效 v2，不越权跨班（乙班返回 403）、不召回旧版或已下架文档；检索器整体故障时独立检索返回 `503 RETRIEVAL_UNAVAILABLE`，导师流标明 `retrieval == "UNAVAILABLE"` 并提示「检索暂不可用」 |
| `test_similar_teacher_priority_independent_solver_conflict_discard_and_report_lifecycle` | T-ERR、T-QA | 教师题足够时全部返回 `origin == "TEACHER"` 且零模型调用；无教师题两轮冲突（4 次调用）返回空列表并提示回看资料；1 教师题 + 1 缺额首次冲突后重生成复核通过，独立求解消息严格为无历史双消息且仅含 `知识点/题型/题干/选项`（无初答/解析/方向/学生答案）；两轮仍冲突绝不发起第 3 轮，仅保留教师题；AI 题报错后立即停推（原题提交返回 `409 CARD_UNAVAILABLE`、同类题不再抽中），修订后首次复核冲突仍拦截（`409 REVIEW_CONFLICT`），独立复核通过后生成替代版恢复重练与抽取（原版标 `RETIRED`）；另验证简答题修订复核时唯一答案哨兵不出现在求解上下文中 |
| `test_br13_assignment_restriction_preserved_across_mistakes_and_variants` | T-HW、T-ERR、BR-13 | 作业提示模式启用并延期后，在原截止至新截止之间：错题同类题不触发模型生成、过滤解析中含全角受限答案的题卡、签发安全教师题并继承原 `assignmentId`；作答变式题不返回 `correctAnswer` 与 `explanation`；作业问答流仅给安全提示方向且零引用不泄题；越过最终截止后重发同一作答标识才按权开放解析 |
| `test_table_5_1_full_external_outage_and_rate_limit_preserves_submission` | V3.3 表 5-1、T-COACH、T-REV、T-QA | `MP_REMOTE_ENABLED=0` 断开模型时：地图草稿 `503 MODEL_UNAVAILABLE`、报告建议 `UNAVAILABLE`、教练步骤记 `MODEL_UNAVAILABLE`、问答降级展示核验原文并保存引用；本地知识地图编辑、历史问答与引用回看、自建自测卡判分、到期复习清单、班级/个人统计报告与个人 PDF 导出、手动录题均正常；OCR 失败与超时均保留已上传原图字节、转手动录入并保留已填内容，重访确认稿不再触发 OCR；微信投递失败记 `FAILED` 不改站内复习排期且 Web 密码登录正常；滚动 60 秒内完成 10 次教练+导师请求后，第 11 次导师与教练请求均返回 `429 RATE_LIMITED` 并提示「仍可交卷」，限流当下提交题卡仍正常成功并严格按 BR-09 结算（0.20→0.40 间隔 6 天；答错 0.40→0.30 于 10 分钟后进入复习清单），60 秒窗口滑出后恢复 |
| `test_quota_lock_blocks_outbound_at_limit_without_touching_repo_ledger` | 成本与授权安全 | 临时目录创建 `0600` 权限计数库（不覆盖已有库、不触碰 `.local/evaluation.sqlite3`），拒绝非授权域名与路径；耗尽 2/2 额度后 `quota.status(reserve=...)` 与 `quota.charge(...)` 直接抛出 `QuotaError`，生产 `Endpoint`/`Chat` 在进入网络传输前即以 `VERIFICATION_LIMIT` 拦截，外发请求数为 0 |

## 评测汇总、待串行项与未验证缺口

详细口径、降级矩阵与可复跑命令见 [docs/ai-quality.md](../../../docs/ai-quality.md)。

| 评测项 | 性质与来源 | 当前状态 | 说明与复测入口 |
| --- | --- | --- | --- |
| AI 质量治理与表 5-1 降级综合集成 | 离线生产路由 + 隔离替身 | **已通过**（7/7） | 见上表；复跑见上方 `pytest` 命令 |
| P3 资料检索全量（1 万份 × 50 段） | 本机回环真实服务 + 无权重词元向量 + FTS5 | **待主集成串行执行并回填实测数据** | 30 份小样本见 [DEV-012 记录](../../M4/DEV-012/verification.md)；全量命令：`.venv/bin/python -m tools.performance.search --full > .local/p3-full.json` |
| P6 错题 OCR（20 张 ≤2 MB 题图） | 本机 Chrome + 系统 Tesseract | **待主集成串行执行并回填实测数据** | 命令：`.venv/bin/python -m tools.performance.learning --scenario ocr --out .local/p6.json`（仅覆盖合成英文印刷体，手写与实拍另验） |
| P4 / P5 离线浏览器工具自检（`--smoke`） | 本机 Chrome + 隔离替身 | **待主集成串行执行并回填实测数据** | 仅校验页面计时工具链路，**不具备 P4/P5 性能达标评定资格**；命令见 [tools/performance/learning/README.md](../../../tools/performance/learning/README.md) |
| P4（20 问）与 P5（教练/地图各 20 次）真实模型计时 | 计费外部模型（DeepSeek） | **未验证（受 21/21 额度授权限制）** | M3 功能探针见 [M3 验收](../../M3/acceptance.md)；M4/M5 因 21/21 额度锁定未发起付费调用；获批新额度后按单账号 ≥7 秒间隔执行 `--deepseek` |
| 教师确认质量抽检（答案正确数 / 知识点匹配数 / 样本量） | 任课教师人工抽检真实样例 | **样本量 = 0，待教师确认** | 答案正确数 = 0（待测）、知识点匹配数 = 0（待测）、样本量 = 0；严禁以合成测试替身冒充教师评测 |

## 交付清单与交接

- 新增质量治理与故障降级总览文档：[docs/ai-quality.md](../../../docs/ai-quality.md)
- 新增 M5 综合质量治理与外部依赖降级集成测试：[tests/integration/test_m5_quality_degradation.py](../../../tests/integration/test_m5_quality_degradation.py)
- 新增本验证记录草稿：[evidence/M5/DEV-015/verification.md](verification.md)
- 更新决策摘要 `### DEV-015` 小节：[docs/decisions.md](../../../docs/decisions.md)
