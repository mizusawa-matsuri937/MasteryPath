# MasteryPath · AI 质量治理与外部故障降级

本文面向 [DEV-015](tasks.md#dev-015)（Issue #15）与 [M5 联合验收](tasks.md#m5)，统一说明 MasteryPath 在模型授权与成本边界、AI 质量治理与教师抽检口径、以及对应 V3.3 表 5-1 的外部依赖故障降级策略。规格基线见 [spec.md](spec.md)，模块职责与写入边界见 [design.md](design.md)，底层适配说明见 [learning/providers/README.md](../learning/providers/README.md)。

## 模型授权与成本边界

### 默认离线基线

- **生成模型**：默认离线模式运行（启动器 `--llm off`，环境变量 `MP_REMOTE_ENABLED=0`），不自动读取或调用外部收费 API，也不下载或启动本地大模型权重。
- **资料检索**：内置无权重 512 维有符号特征哈希词元向量（`local:word-cjk2-512-v1`，中文含单字与相邻双字、其他语种按词切分）配合 SQLite FTS5 关键词检索，默认分段 800 字符、重叠 80 字符，单次最多返回 4 段且总计不超过 4,000 字符。
- **扫描件与题图识别**：默认复用系统已安装的 Tesseract（`MP_OCR_PROVIDER=tesseract`，`MP_OCR_LANG=chi_sim+eng`）；独立部署如显式启用外部 HTTP OCR，须同时满足 `MP_REMOTE_ENABLED=1`、HTTPS 端点与人工审阅清单 `MP_OCR_APPROVED_IMAGES`（逐行记录去元数据 PNG 的 SHA-256 摘要，缺失或不匹配即以 `OCR_NOT_REVIEWED` 拦截）。

### 历史授权记录与额度锁定状态

- **M3 功能探针实测（已获准）**：在 M3 阶段曾获准针对 DeepSeek 官方接口执行功能探针，详见 [M3 集成验收](../evidence/M3/acceptance.md)。`.venv/bin/python -m tests.learning.course.probe --deepseek` 与 `.venv/bin/python tools/smoke_learning.py --deepseek` 均以退出码 0 通过，验证默认型号、课程讲义引用、作业延期受限与解禁、个人讲义换版定位（第 8 页 → 第 10 页）、4 模块地图草稿、教练出题与待答恢复、同答重发及断模型备份还原。该组记录仅作为功能联通样本，**不代表 P4/P5 性能达标或教师教学质量确认**。
- **M4 / M5 额度锁定与未验证声明**：本机验收计数库 `.local/evaluation.sqlite3` 经用户锁定在 **21 / 21** 上限，M4 与 M5 期间未再发起任何收费 API 请求，也严禁修改、重置或绕过该计数库。因此：
  - **P4（20 个固定问题，每问 ≤100 字、输出 ≤500 字，首字 ≤3 秒、全文 ≤15 秒）**：当前明确标记为 **「未验证（受 21/21 额度授权限制）」**。
  - **P5（教练单步 ≤20 秒、地图草稿 ≤30 秒，各 20 次）**：当前明确标记为 **「未验证（受 21/21 额度授权限制）」**。

### 额度锁与外发隐私保护机制

- **跨进程原子额度锁**（[quota.py](../learning/providers/quota.py)、[deepseek.py](../tools/deepseek.py)）：验收模式要求计数库文件权限为 `0600`、不可覆盖重置；通过 SQLite `BEGIN IMMEDIATE` 在网络 I/O 之前原子预留名额，失败、重试及 `/models` 型号查询均独立计次；当 `used >= limit` 时直接抛出 `QuotaError`（客户端映射为 `ProviderError("VERIFICATION_LIMIT")`）并阻断外发，且仅允许访问 `https://api.deepseek.com` 的 `/chat/completions` 与 `/models`。
- **去标识与拒绝外发**（[remote.py](../learning/providers/remote.py)）：外发前自动清理姓名、学号、手机号、邮箱、身份证号及凭据模式；无法确认清除的个人信息上下文直接抛出 `UNSAFE_INPUT` 停止发送。资料分段前执行全文与跨页隐私检查并记录 `remote_safe` 标记，未通过检查的片段禁止外发至远端模型。

### 可复跑评测命令与约束

以下工具命令均可在获准环境或主集成串行窗口中直接复跑（详细参数见 [P3 检索说明](../tools/performance/search/README.md) 与 [P4～P6 页面计时说明](../tools/performance/learning/README.md)）：

| 场景 | 命令 | 口径与执行约束 | 当前状态 |
| --- | --- | --- | --- |
| P3 小样本 / 全量 | `.venv/bin/python -m tools.performance.search --documents 30 > .local/p3-small.json`<br>`.venv/bin/python -m tools.performance.search --full > .local/p3-full.json` | 1 万份 × 50 段（50 万段），预热 5 次 + 正式 30 次；原件首字节 ≤1.5 秒，前 4 段检索 ≤2.0 秒；全量需约 7 GiB 临时磁盘余量并单人串行执行 | **本机全量已实测通过**（10,000 份 × 50 段：原件 P95 2.028 ms，检索 P95 959.849 ms；本机回环，不含公网 HTTPS 与双机拓扑证明，详见 [DEV-015 验证记录](../evidence/M5/DEV-015/verification.md)） |
| P4 / P5 离线工具自检 | `.venv/bin/python -m tools.performance.learning --scenario tutor --smoke --out .local/check-tutor.json`<br>`.venv/bin/python -m tools.performance.learning --scenario coach --smoke --out .local/check-coach.json`<br>`.venv/bin/python -m tools.performance.learning --scenario map --smoke --out .local/check-map.json` | 单条页面链路自检，注入隔离替身（`offline-test-double`），**明确不具备 P4/P5 性能达标评定资格** | **离线工具链路已核对**（三项均退出 0、`withinSampleLimits: false`，不计达标） |
| P4 / P5 真实模型计时 | 在另行获批新额度后，用 `.venv/bin/python -m tools.deepseek init --limit N` 初始化新计数库，将上述 `--smoke` 替换为 `--deepseek` | 固定模型与资料版本，单账号，预热 5 次 + 正式 20 次，**同账号两次请求间隔 ≥7 秒**；P4 问 ≤100 字、答 ≤500 字；P5 教练与地图分别报告样本量、P95、最大值、失败/超时/降级 | **未验证（受 21/21 额度授权限制）** |
| P6 题图 OCR 计时 | `.venv/bin/python -m tools.performance.learning --scenario ocr --out .local/p6.json` | 5 次预热 + 20 张（JPEG/PNG 各 10 张，均 ≤2 MB）合成印刷题图，确认上传至可编辑回填 ≤5 秒（系统 Tesseract，手写与实拍另验） | **本机样本已实测通过**（20/20，P95 214.0 ms / 最大 214.1 ms，详见 [DEV-015 验证记录](../evidence/M5/DEV-015/verification.md)） |

## AI 质量治理与教师确认抽检口径

本系统严格区分 **技术机制核验（离线可自动复验）** 与 **真实教学质量评测（需教师确认样例与授权模型）**。任何基于离线合成测试替身的通过结果，均只证明服务端控制流与边界规则生效，**绝不用于替代真实模型语义质量或教师抽检正确率**。

### 技术机制核验清单

| 治理项 | 规则与实现机制 | 核心模块与自动化测试 |
| --- | --- | --- |
| 题源标明与教师题优先 | 题卡明确标明 `origin`（`TEACHER` / `AI` / `SELF`）；UC-15 课程错题同类题优先抽取本班可用教师题，数量足够时不构造模型调用；含生成题时展示「AI 生成，仅供参考。」 | [similar.py](../learning/mistakes/similar.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |
| 独立求解不见初答 | 缺额生成题复核与报错修订复核均经 `cards.independent_answer` 构造全新无历史消息，仅传 `知识点`、`题型`、`题干`、`选项` 四个字段，不传初答、解析、方向或学生作答；同时检测题干/选项内夹带的答案注释或指令注入 | [cards.py](../learning/tutor/cards.py)、[similar_generation.py](../learning/mistakes/similar_generation.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |
| 有限重试与冲突丢弃 | 每个缺额首次独立复核冲突后，换考查角度最多再生成并复核一次（共最多 2 轮）；两轮仍冲突、发生服务故障或中途权限/作业限制变化时，放弃生成缺额，仅保留已抽到的教师题，无可用教师题时提示「暂时没有可用的同类题，请先回看本课资料。」 | [similar_generation.py](../learning/mistakes/similar_generation.py)、[similar.py](../learning/mistakes/similar.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |
| 报错立即停推与复核恢复 | 通过 `/api/v1/feedback/report` 对 AI 生成题报错后，同事务置题版 `REPORTED`、写入 `blocked_generations` 并终止等待中的教练步骤，立即停推且原题不可再交；本人修订后须经独立求解复核通过（`/review`）才生成替代版本恢复可用，原版标 `RETIRED` 保留历史判分依据；教师题报错仅排除该生再次抽中原版 | [reports.py](../learning/tutor/reports.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |
| 引用真实绑定与无依据边界 | 问答检索先验权并限生效版本（≤4 段、≤4,000 字符）；流式输出经 `markers.validate` 仅放行 `1..len(hits)` 合法标号，过滤一切虚构标号；落盘前再经 `verify_markers` 与 `resolve_reference` 核验；无命中返回 `retrieval == "EMPTY"`，通用回答明确标「未引用资料。」且零虚构引用；历史引用按固定版本与片段重验权限，失效返回 `410 SOURCE_UNAVAILABLE` | [dialogue.py](../learning/tutor/dialogue.py)、[markers.py](../learning/tutor/markers.py)、[retrieval.py](../learning/library/retrieval.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |
| BR-13 作业限制防泄题 | 作业提示模式开启或未过最新截止（含延期后新截止）时，问答、教练、题卡、重发、引用、错题与同类题变式统一按 `learning/course/policy.py` 校验：不泄题、不返回受限解析、过滤含受限答案的候选题卡，并禁止受限错题触发模型生成 | [policy.py](../learning/course/policy.py)、[similar.py](../learning/mistakes/similar.py)、[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |

### 教师确认抽检统计口径与当前状态

按 [spec.md](spec.md#rules) 规定，真实教学质量抽检必须由任课教师基于获授权的去标识课程样例独立确认，并分别报告以下三项独立指标（不合并为单一评分，也不以合成样本填充）：

1. **答案正确数**：教师复核确认题干无歧义、参考答案与判分依据完全正确的生成题数量。
2. **知识点匹配数**：教师复核确认考查内容准确落入指定知识点的生成题数量。
3. **样本量**：完成任课教师独立审阅并确认的有效生成题总数（分母）。

| 统计项 | 当前实测值 | 状态说明 |
| --- | --- | --- |
| 教师确认样本量 | **0** | **待教师确认**（当前尚未获得教师签字确认的真实课程评测样例） |
| 答案正确数 | 0（待测） | 样本量为 0，不计算正确率 |
| 知识点匹配数 | 0（待测） | 样本量为 0，不计算匹配率 |
| 离线技术核验 | 已通过 | 仅证明题源、独立复核、两轮冲突丢弃、停推恢复与引用过滤机制符合规格，**不代表教学质量** |

**后续补测前提**：获得脱敏且获课程使用授权的真实题库与讲义样本、获批可用模型调用额度、以及任课教师独立人工抽检确认记录后，按上述三项指标独立回填至验收文档。

## 外部依赖故障降级矩阵（V3.3 表 5-1）

下表逐项对应 V3.3 表 5-1 的外部服务依赖，以及滚动 60 秒 10 次主动 AI 请求限流保护策略：

| 依赖 / 保护项 | 触发条件 | 用户可见替代行为 | 本地保留功能 | 实现与自动化测试路径 |
| --- | --- | --- | --- | --- |
| 大语言模型（LLM） | 未配置、`MP_REMOTE_ENABLED=0`、超时（问答首次无正文超时自动重试 1 次后仍失败）、断流（`STREAM_INTERRUPTED`）或服务不可用（`MODEL_UNAVAILABLE` / `PROVIDER_UNAVAILABLE`） | 问答返回 `DEGRADED`（有命中时展示核验原文片段并提示「导师服务暂不可用。以下仅展示资料原文。」，无命中提示稍后重试）；断流保留原问题可重试；地图草稿返回 `503 MODEL_UNAVAILABLE` 提示手动编辑；教练记录失败原因 `MODEL_UNAVAILABLE`；学情建议返回 `UNAVAILABLE`；错题分类推荐转手选或暂不归类；同类题缺额停生成，仅保留教师题或提示回看资料 | 本地知识地图手动编辑与修订、历史问答与核验引用回看、自建自测卡（`SELF`）与既有题卡提交判分、到期复习清单与改期、班级/个人学情统计数值与个人 PDF 导出、手动录题与教师题练习 | [dialogue.py](../learning/tutor/dialogue.py)、[maps.py](../learning/tutor/maps.py)、[coach/routes.py](../learning/coach/routes.py)、[similar.py](../learning/mistakes/similar.py)、[advice.py](../server/reports/advice.py)；[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py)、[test_m4_resilience.py](../tests/integration/test_m4_resilience.py) |
| 向量编码 / 检索服务 | 向量编码器不可用、编码器版本不兼容（`INDEX_MISMATCH`）或向量检索超时（>2 秒预算）；或检索器整体故障 | 编码器不可用或超时 >2 秒时，在同一授权生效版本范围内自动降级 SQLite FTS5 关键词检索（`method == "KEYWORD"`），绝不越权跨班或召回已下架/历史版本，仍遵守 ≤4 段、≤4,000 字符上限；检索器整体故障时，独立检索返回 `503 RETRIEVAL_UNAVAILABLE`，导师问答标明 `retrieval == "UNAVAILABLE"` 并提示「检索暂不可用。」（严格区分于无命中 `EMPTY`） | 同一授权生效范围内的关键词检索、历史固定版本引用回查、受控原件读取、本地学习与复习功能 | [library/retrieval.py](../learning/library/retrieval.py)、[server/retrieval.py](../server/retrieval.py)、[dialogue.py](../learning/tutor/dialogue.py)；[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py)、[test_retrieval.py](../tests/learning/test_retrieval.py) |
| OCR 识别服务 | 系统 Tesseract 失败、外部 HTTP OCR 未过审阅清单（`OCR_NOT_REVIEWED`）或超时（服务端 4.7 秒 / 界面 5 秒上限） | 返回对应状态码（`OCR_TIMEOUT` / `OCR_FAILED` / `OCR_NOT_REVIEWED` / `OCR_UNAVAILABLE`）与空识别文本，提示转手动录入；已上传原图落库保留，界面保留已填内容；重访已确认错题不再重新触发 OCR | 本人本班原图回看（`/api/v1/mistakes/images/{imageId}`）、手工录入与人工校对确认错题、同类题练习与轮次推进；扫描 PDF 原件保留可人工确认 | [images.py](../learning/mistakes/images.py)、[ocr.py](../learning/providers/ocr.py)；[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py)、[test_m4_resilience.py](../tests/integration/test_m4_resilience.py)、[test_capture.py](../tests/learning/mistakes/test_capture.py) |
| 微信平台 | 换证失败、无订阅模板、投递接口不可用或超时（`ProviderFailure`）、重复回执或拒收 | Web 密码登录入口始终可用；投递失败记录当日 `FAILED` 状态且不重复盲发，不改动任何排期；无模板时不阻断复习清单读取 | 站内到期复习清单（`/api/v1/reviews`）独立可用且排期不改、Web 密码登录与全部个人/课程学习功能正常 | [dispatch.py](../server/wechat/dispatch.py)、[adapter.py](../server/wechat/adapter.py)；[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py)、[test_m4_resilience.py](../tests/integration/test_m4_resilience.py)、[test_replay.py](../tests/server/wechat/test_replay.py) |
| 主动 AI 请求限流（运行保护） | 同一学习者滚动 60 秒内主动发起的导师提问与教练请求（新建/推进）合计达 10 次后发起第 11 次请求 | 第 11 次请求返回 `429 RATE_LIMITED`，提示剩余等待秒数并明确告知「仍可交卷。」；窗口滑出 60 秒后自动恢复 | 题卡作答提交（`/api/v1/attempts/submit`）完全不受限流影响，正常判分并按 BR-09 原子结算掌握度、难度系数与复习排期；历史回看、复习清单与本地编辑均不受影响 | [shared.py](../learning/tutor/shared.py)、[records.py](../learning/tutor/records.py)、[coach/routes.py](../learning/coach/routes.py)；[test_m5_quality_degradation.py](../tests/integration/test_m5_quality_degradation.py) |

## M5 验收衔接与验证记录

DEV-015 已在离线生产装配下完成上述全部质量治理机制、引用核验、BR-13 限制、表 5-1 全面断网降级、限流保护及临时额度锁的集成自动化验证，并在 `d343906` 基线上串行完成 P3 全量（1 万份 × 50 段）、P6（20 张合成题图）实测与 P4/P5 离线 `--smoke` 工具链路核对，详见 [DEV-015 验证记录](../evidence/M5/DEV-015/verification.md)。P4/P5 真实模型 20 轮计时、手写/实拍题图与教师确认抽检保持诚实标注为未验证 / 待教师确认。
