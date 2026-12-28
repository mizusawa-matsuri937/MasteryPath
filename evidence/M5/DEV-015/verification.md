# DEV-015 · AI 质量治理、P3 全量、P6 实测与服务降级验证记录

2026-12-28，[Issue 15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15)，实施 `part3`（复核 `part1`）。覆盖 T-REF、T-COACH、T-ERR、T-QA、BR-08、BR-09、BR-13、V3.3 表 5-1 外部故障降级，以及 P3 全量（1 万份 × 50 段）、P6（20 张题图）实测与 P4/P5 工具自检和授权边界说明。基线提交 `d343906`（M4 合入主线）。本记录如实区分已实测、离线替身自检与未验证缺口，不代表教师签收或付费外部模型 P4/P5 性能达标。

## 环境与边界声明

- **受测环境**：macOS 26.5.1 arm64，Python 3.11.15，SQLite 3.53.1。复用项目锁定依赖，全程设置 `MP_REMOTE_ENABLED=0`，使用无权重 512 维词元向量（`local:word-cjk2-512-v1`）与 SQLite FTS5，未下载或启动任何本地大模型权重。
- **DeepSeek 21/21 额度未动用**：仓库外本机计数库 `.local/evaluation.sqlite3` 锁定为 **21 / 21** 上限。本次 DEV-015 并行实施期间**零次**调用真实 DeepSeek API，未读取或修改密钥文件与真实计数库，未发送真实微信消息。额度锁验证完全在 `pytest` 临时目录内针对隔离 SQLite 文件执行。
- **串行实测与边界**：按 M5 协作安排，轻量质量治理与降级集成测试在独立工作树完成；P3 全量（1 万份 × 50 段）、P6 浏览器 OCR（20 张题图）以及 P4/P5 离线 `--smoke` 工具自检均在无并行负载、显式 `MP_REMOTE_ENABLED=0` 条件下于 `d343906` 应用与前端构建上串行完成，结果见下方实测章节与脱敏 JSON 附件。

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

## P3 全量（1 万份 × 50 段）、P6 题图实测与 P4/P5 工具核对

以下计时均在 Apple M4 Pro（12 核 / 24 GB 内存）、macOS 26.5.1 arm64、Python 3.11.15、SQLite 3.53.1、Chrome 159.0.8154.113、Node v24.22.0、Tesseract 5.5.2（系统已装）上单人串行完成，全程 `MP_REMOTE_ENABLED=0`，本机回环 HTTP。

### 1. P3 全量资料检索实测（10,000 份 × 50 段 = 500,000 段）

执行命令：`MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.search --full > .local/p3-full.json`，退出码 **0**，脱敏逐条数据见 [p3-full.json](p3-full.json)（移除无关宿主机卷余量）。

- **规模与资源核验**：`fullScale=true`、`passedLocalChecks=true`；真实通过 `/api/v1` 逐卷上传 **10,000** 份资料，每份恰为 **50** 段，共 **500,000** 条生效 512 维词元向量（`local:word-cjk2-512-v1`）；原件合计 391,414,000 字节，SQLite 数据库 3,020,902,400 字节（约 3.02 GB），入库耗时 445.24 秒，工作目录峰值分配 3,036,680,192 字节，进程峰值常驻内存 143.3 MB，退出后临时目录已自动回收（`temporaryRemoved: true`）。
- **计时结果**（两项均先预热 5 次无失败，正式各 30 样本全部计入分母）：

| P3 指标 | 预热（成功/总数 / 最大） | 正式样本数 | P95（ms） | 最大值（ms） | 单次上限 | 失败 / 超限 / 超时 / 降级 | 本地样本结论 |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| 原件首字节（`original`） | 5 / 5（最大 5.281 ms） | 30 | **2.028** | **2.147** | 1,500 ms | 0 / 0 / 0 / 0 | 通过（30/30 正常） |
| 固定 30 问前四段检索（`search`） | 5 / 5（最大 976.090 ms） | 30 | **959.849** | **966.512** | 2,000 ms | 0 / 0 / 0 / 0 | 通过（30/30 正常） |

- **1 万份库上的授权与故障控制样本（计时后另测，不混入分母）**：`crossClass: true`（跨班原件与检索均 403）、`history: true`（换版后旧版回看有效、新检索仅取新版）、`noMatch: true`、`injectedOutage: "RETRIEVAL_UNAVAILABLE"`（HTTP 503）、编码器正常向量 `80.0 ms`、编码器不可用同范围降级 `KEYWORD`（`78.9 ms`）、编码器超时 >2s 同范围降级 `KEYWORD`（`2,106.0 ms`）、`revokedDuringQuery: true`（在途退班即拦截 403）、`revoked: true`。

### 2. P6 错题识别实测（20 张 ≤2 MB 题图，真实 Chrome + Tesseract）

执行命令：`MP_REMOTE_ENABLED=0 .venv/bin/python -m tools.performance.learning --scenario ocr --out .local/p6.json`，退出码 **0**，脱敏逐条数据见 [p6-ocr.json](p6-ocr.json)。

- **输入与边界**：由 `tools/performance/learning/samples.py` 生成 25 张合成英文印刷体题图（5 张预热 + 20 张正式，12 张 JPEG + 13 张 PNG，单张字节 24,982～34,665 B，均远小于 2,000,000 B），经真实 Chrome 选图上传并调用系统 Tesseract 5.5.2，计至可编辑题干回填可见。
- **实测结果**：`phase: "application"`、`warmups: 5`（0 失败）、`samples: 20`、`ok: 20`、失败/超时/降级均为 **0**；**P95 = 214.0 ms**、**最大值 = 214.1 ms**（单次上限 5,000 ms，超限 0，20/20 标题匹配，`withinSampleLimits: true`）。明确边界：仅覆盖合成英文印刷体，**手写与真实手机拍照题图仍未验证**。

### 3. P4 / P5 计时工具离线自检与未验证边界

- **工具链路离线自检（`--smoke`，隔离测试替身 `offline-test-double`，零 DeepSeek 请求）**：
  - `tutor --smoke`：退出 0，`phase: "test-double"`，`samples: 1`，`firstMs=47.2 ms`、`completeMs=47.2 ms`，`withinSampleLimits: false`；
  - `coach --smoke`：退出 0，`phase: "test-double"`，`samples: 1`，`completeMs=47.0 ms`，`withinSampleLimits: false`；
  - `map --smoke`：退出 0，`phase: "test-double"`，`samples: 1`，`completeMs=48.1 ms`，`withinSampleLimits: false`。
- **明确边界**：上述 `--smoke` 仅核对浏览器点击计时、DOM 可见判据与退出码链路，**绝不具备 P4/P5 性能达标评定资格**。因 DeepSeek 计数库锁为 **21 / 21**，P4（20 问）与 P5（教练/地图各 20 次）的真实模型计时严格记为**未验证（受额度授权限制）**。

## 评测汇总与未验证缺口

详细口径、降级矩阵与可复跑命令见 [docs/ai-quality.md](../../../docs/ai-quality.md)。

| 评测项 | 性质与来源 | 当前状态 | 说明与证据 |
| --- | --- | --- | --- |
| AI 质量治理与表 5-1 降级综合集成 | 离线生产路由 + 隔离替身 | **已通过**（7/7） | 见上表；[test_m5_quality_degradation.py](../../../tests/integration/test_m5_quality_degradation.py) |
| P3 资料检索全量（1 万份 × 50 段） | 本机回环真实服务 + 无权重词元向量 + FTS5 | **本机全量通过**（30/30） | 原件 P95 2.028 ms（≤1.5s），检索 P95 959.849 ms（≤2s）；见 [p3-full.json](p3-full.json)（不含公网 HTTPS 与双机拓扑证明） |
| P6 错题 OCR（20 张 ≤2 MB 题图） | 本机 Chrome + 系统 Tesseract 5.5.2 | **本机样本通过**（20/20） | P95 214.0 ms / 最大 214.1 ms（≤5s）；见 [p6-ocr.json](p6-ocr.json)（仅合成英文印刷体，手写与实拍未验证） |
| P4 / P5 离线浏览器工具自检（`--smoke`） | 本机 Chrome + 隔离替身 | **工具链路已核对**（不计达标） | tutor/coach/map 各 1 条自检退出 0，`withinSampleLimits: false` |
| P4（20 问）与 P5（教练/地图各 20 次）真实模型计时 | 计费外部模型（DeepSeek） | **未验证（受 21/21 额度授权限制）** | M3 功能探针见 [M3 验收](../../M3/acceptance.md)；M4/M5 零付费调用；获新授权后按单账号 ≥7 秒间隔执行 `--deepseek` |
| 教师确认质量抽检（答案正确数 / 知识点匹配数 / 样本量） | 任课教师人工抽检真实样例 | **样本量 = 0，待教师确认** | 答案正确数 = 0（待测）、知识点匹配数 = 0（待测）、样本量 = 0；严禁以合成替身冒充教师评测 |

## 交付清单与交接

- 新增质量治理与故障降级总览文档：[docs/ai-quality.md](../../../docs/ai-quality.md)
- 新增 M5 综合质量治理与外部依赖降级集成测试：[tests/integration/test_m5_quality_degradation.py](../../../tests/integration/test_m5_quality_degradation.py)
- 新增本验证记录草稿：[evidence/M5/DEV-015/verification.md](verification.md)
- 更新决策摘要 `### DEV-015` 小节：[docs/decisions.md](../../../docs/decisions.md)
