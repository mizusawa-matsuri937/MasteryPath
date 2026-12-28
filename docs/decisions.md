# 项目决策与交接

## 启动基线

- 采用 V3.3 的用例与验收编号。用五个协作里程碑组织两次产品迭代及共同交付。保留学习者与课程共享对象的区别。
- 采用三人轮换复核。先共享接口、合成样例和验收口径，独立实现后再在同一提交上联调。每个包都有可直接复用的交付说明。
- 统一作答签发与判分入口。教练只观察已保存的结果，复习清单读取个人排期，作业限制在所有输出入口复用。
- 本仓库仅发布开发所需的规格摘要和合成数据。真实资料、测试授权与成员身份另行保管。

## 如何记录

每项任务在对应小节写 1～3 段，涵盖关键选择、理由、兼容影响、使用 AI 辅助时的核查方式及验证记录链接。涉及下一阶段时注明所需文件、命令和接口版本。下列项目为记录入口，当前结果以对应 PR 与 evidence 中的实测为准。

### DEV-001

[#1](https://github.com/mizusawa-matsuri937/MasteryPath/issues/1)　搭建 Web 学习空间，支持路径、地图与资料关联 · [交付条件](tasks.md#dev-001)

React 与 TypeScript 客户端使用同源会话。首次进入先建立服务端会话，再并行取路径和库，生产包不内置样例。路径草稿只在确认时写入，保存白名单保留修订号和稳定标识。目录与全图共用选点，历史原文按版本和片段重新验权。

AI 辅助实现后，part2 与独立体验 Agent 复核了真实 Chrome 操作。已修复新建库未预选、冲突版本不易找到、跨标签新资源未刷新、失败提示与移动抽屉焦点。详见[验证记录](../evidence/M1/DEV-001/verification.md)和 [M2 展示样例](../fixtures/m2/web.json)。

### DEV-002

[#2](https://github.com/mizusawa-matsuri937/MasteryPath/issues/2)　建立个人空间服务，持久化路径、地图和资料归属 · [交付条件](tasks.md#dev-002)

个人空间用独立的学习者标识保存，浏览器只持有随机 HttpOnly 会话。路径修订、关联变更、知识点停用通知与地图历史共用写事务。原件在同库按版本保存，解析和外部调用在写事务外执行，切换前复核所有者、最新候选和同版重试代次。

开发 Agent 依据 V3.3 图 3-10、3-14 对照契约，通过临时 SQLite、授权负例、8 个并发修订及真实进程重启复核。独立审查发现的零宽主题与 UTF-16 文件问题已修复。见[验证记录](../evidence/M1/DEV-002/verification.md)与[M2 题卡及复习样例](../fixtures/m2/assessment.json)。

### DEV-003

[#3](https://github.com/mizusawa-matsuri937/MasteryPath/issues/3)　实现资料解析、版本索引与授权检索 · [交付条件](tasks.md#dev-003)

资料服务采用 PDFium 逐页提取、FTS5 关键词与可替换向量编码器。在线检索同时限定已授权版本和当前生效指针，历史引用按固定片段回查。待建正文和原件可复用，补建不重复发起 OCR。正文在分段前按全文及跨页检查，减少身份字段与值被分开的风险。

part3 开发 Agent 用合成讲义、真实本机 BGE、Qwen 和 Tesseract 检查适配。按独立复核补了分隔书写的身份标识和单段超预算边界。详见[验证记录](../evidence/M1/DEV-003/verification.md)、[服务接入](../learning/providers/README.md)和[M2 输入](../fixtures/m2/learning.json)。

### DEV-004

[#4](https://github.com/mizusawa-matsuri937/MasteryPath/issues/4)　打通学习端的导师问答、教练练习与到期清单 · [交付条件](tasks.md#dev-004)

Web 沿用同源会话，以范围、知识点和学习方式隔离界面。草稿确认才写入，停用后保留只读历史。导师按事件流增量展示，只将有对应来源的独立标记转为引用。模型输出按纯文本或受限 KaTeX 公式呈现，引用原文另行核验。题卡提交失败保留原答案和作答标识，重练由服务端签发，带父标识的教练重练不回写旧运行。

part1 与题卡专项 Agent 实施。part2、体验和需求审查 Agent 独立验证，补齐停用历史、修订版重练、流中失权清空原文及快速输入焦点。详见[验证记录](../evidence/M2/DEV-004/verification.md)、[Web 操作与复现](../web/README.md)、[M3 显示样例](../fixtures/m3/web.json)。

### DEV-005

[#5](https://github.com/mizusawa-matsuri937/MasteryPath/issues/5)　统一题卡判分、个人进度与复习历史 · [交付条件](tasks.md#dev-005)

2026-12-28 · UC-04、UC-10 统一以服务端作答标识识别一轮。按原文区分重交和冲突，判分匹配时才规范简答空白。有效判分与进度、历史排期、关联错题更新在同一个写事务中，教练在提交后独立观察。整数保存掌握度与难度系数，同毫秒按落库序号排序。首次实际到期与后续改期分别记录，未打开清单也可反算完成率。见[接入说明](../server/assessment/README.md)和[交接样例](../fixtures/m3/assessment.json)。

业务、原件、索引和引用由同一数据库快照恢复。每日首份完整快照保留七个北京时间自然日，恢复写入新路径并复查完整性。参见[备份演练](../deploy/backup.md)与[验证记录](../evidence/M2/DEV-005/verification.md)。

### DEV-006

[#6](https://github.com/mizusawa-matsuri937/MasteryPath/issues/6)　接入地图生成、资料问答与可恢复的 AI 教练 · [交付条件](tasks.md#dev-006)

提问先持久保存，成功后将回答、核验引用和可选题卡同事务写入。短期消息只选取仍然有权使用的内容，未标号的回答也保留来源依赖。教练只观察与当前运行匹配的已提交作答，最后一步出题仍可提交。报错题立即停推，私人路径中的本人纠正稿由独立模型复算，确认后新建题卡版本。

part3 及教练专项开发 Agent 对照 V3.3 图 3-2、3-13 至 3-15，用控制时钟、并发、权限变化、真实 BGE 与 Qwen 验证工作流。独立复核发现的引用参数冲突、失权提示、跨轮权限与同题重复版本已修正。见[验证记录](../evidence/M2/DEV-006/verification.md)和[M3 题库及权限交接](../fixtures/m3/README.md)。

### DEV-007

[#7](https://github.com/mizusawa-matsuri937/MasteryPath/issues/7)　搭建教师、学生与管理员的 Web 工作区 · [交付条件](tasks.md#dev-007)

在同一 Web 外壳中保留访客入口和显式认领操作。跨标签只广播切换事件，不存凭据。业务请求附当前学习者标识作一致性校验。按班级与身份切换内容，撤权时关闭原文和旧题。作业草稿在本页按作答标识暂存，受限答案仍由服务端逐次过滤，扫码图片在本机处理。

part1 与管理员、课堂专项 Agent 并行实现，part2、独立需求与体验审查 Agent 核查。按复核结果修正学生人数、手机首屏发送键、切题丢失草稿和窄屏进度。详见[验证记录](../evidence/M3/DEV-007/verification.md)、[使用与复现](../web/README.md)及[M4 跨端样例](../fixtures/m4/web.json)。

### DEV-008

[#8](https://github.com/mizusawa-matsuri937/MasteryPath/issues/8)　实现账号、课程成员、配置与审计服务 · [交付条件](tasks.md#dev-008)

2026-12-28 · UC-12A～E、UC-13A～B。账号、匿名访客、登录会话及课程成员分别持久化。原学习者标识只在双重身份有效、目标无数据且本人确认时关联。禁用立即撤销会话，恢复保留教师资格和未到期锁定。审批、通知和审计共用写事务。参数按各自生效点读取，历史判分与教练运行保留原依据。见[角色、迁移和平台接入](../server/identity/README.md)与[参数规则](../server/settings/README.md)。

学生正式退班后失去本班访问权，保留历史。助教授权只限本班目录和题库，撤销恢复先前关系。课程库与私人库分开授权。截止后原作业只读，真实到期复习可另签独立作答，沿用原作业来源。下阶段交接[合成身份](../fixtures/m4/identity.json)与[统计样例](../fixtures/m4/report-history.json)。

### DEV-009

[#9](https://github.com/mizusawa-matsuri937/MasteryPath/issues/9)　交付课程题库、课程资料与作业期限控制 · [交付条件](tasks.md#dev-009)

课程目录的节复用模块，点和个人进度沿用范围主键。题库修订新增题版，作业保存发布时的教师题版。延期、变更记录和审计同事务写入。原作业截止只读，到期清单发起的独立复习按本人同源排期签发，保留原作业标识且不改变作业视图。

BR-13 在签发、重发、回看、模型调用和流式输出时复核。受限请求只给经检查的方向。直接检索及回看按资料版本核查，跨点复现受限题文时仅隐藏相关内容。part3 及题库、教练专项按 V3.3 图 2-4、3-9、3-20 验证，详见[课程接口](../learning/course/README.md)、[复核与限制](../evidence/M3/DEV-009/verification.md)和[M4 合成输入](../fixtures/m4/learning-origin.json)。

M3 联调期间调整了启动与验收流程。默认用无权重词元向量和 FTS5，复用系统 Tesseract。生成使用服务端配置的 DeepSeek，未配置时保留手工流程。历史 M1、M2 的本地推理样本只说明当时的结果。新验收必须显式授权，测试入口共用 SQLite 计数，发送前原子预留额度，失败、重试及型号发现各计一次。密钥、计数库与原始样本不入库。设置只展示部署准入且获服务确认的备选型号。

### DEV-010

[#10](https://github.com/mizusawa-matsuri937/MasteryPath/issues/10)　实现微信小程序学习、登录与到期摘要 · [交付条件](tasks.md#dev-010)

微信仅接受平台换证身份，建档须明确确认。网页与小程序通过两分钟挑战关联，已有账号绑定追加手机六位配对码，由发起网页确认。开发者工具的同站点请求需同时核对客户端标志和官方来源中的应用编号，不能据此授予会话或任何角色。北京日期下预占一次摘要并扣除一次授权，结果未知时不重复发送，可能漏送一次。见[平台交接](../contracts/m4-wechat.md)和[验证记录](../evidence/M4/DEV-010/verification.md)。

### DEV-011

[#11](https://github.com/mizusawa-matsuri937/MasteryPath/issues/11)　实现个人与班级学情统计、Web 报告和 PDF 导出 · [交付条件](tasks.md#dev-011)

报告按北京时间还原期末快照和历史复习轮次。班级先验任课关系，再去重、合并可比项并检查相关集合相减的剩余人数。潜在披露小样本的总项也要隐藏。建议只能取允许展示的汇总，不负责计算。导出个人 PDF 前复核当前授权和统计。见[报告口径](../contracts/m4-reports.md)和[验证记录](../evidence/M4/DEV-011/verification.md)。

### DEV-012

[#12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12)　实现错题录入、人工校对与同类题练习 · [交付条件](tasks.md#dev-012)

错题保留原始作业与每张题卡的签发知识点。重发和改点后依然按当前权限复核。原图保留在本人的受控范围内，识别超时转手动校对。确认稿、首版和首轮同时保存。有效判分才会把错题轮次与进度、排期一并提交。教师题先选，生成候选与独立求解冲突至多再尝试一轮。见[错题来源与变式](../contracts/m4-mistakes.md)和[验证记录](../evidence/M4/DEV-012/verification.md)。

### DEV-013

[#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13)　验证用户端全流程，整理使用手册与三人演示 · [交付条件](tasks.md#dev-013)

2026-12-28 · 以 M4 集成主线 `d343906` 为基线，完成面向交付与评审的[安装与用户操作手册](user-manual.md)、[S1～S7 子系统架构与表约束说明](architecture-s1-s7.md)、[三人答辩演示脚本与截图索引](defense.md)及干净源代码打包校验工具 [package_delivery.py](../tools/package_delivery.py)。所有角色边界、事务原子性与 11 个迁移（`001`～`011`）的表结构约束均直接对照代码与真实 SQL 迁移核对；答辩演示默认采用 `--demo --llm off` 隔离演练班与多浏览器配置防 Cookie 串号，本地受控演示包仅作相对索引不入库。

打包脚本固定基于 `git archive` 导出至仓库外路径，内置防 ZipSlip、路径穿越与符号链接的安全解压，统一由宿主可信代码在临时干净目录执行 `tools/check_public.py --archive`、文档链接与规格静态核查及目录卫生校验（绝不执行归档内未受信任脚本），输出的 JSON 报告不含开发机路径并支持原子写盘。已在 `d343906` 应用与前端构建上串行实测 P1 三项各 30 次（地图 P95 46.9 ms / 最大 46.9 ms、题卡 P95 29.3 ms / 最大 29.6 ms、清单 P95 45.9 ms / 最大 46.0 ms，零失败零超时），并完成打包校验与 15 项单测，详见[验证记录](../evidence/M5/DEV-013/verification.md)。

### DEV-014

[#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14)　验证部署、并发交卷、权限与备份恢复 · [交付条件](tasks.md#dev-014)

交付 Linux 生产部署、HTTPS 反向代理、权限安全、重启迁移升级与回退说明，明确单列当前单写 SQLite WAL 模块化单体与 V3.3 §5.1 双组参考拓扑的差异，不隐瞒承载边界。后端模板 `deploy/masterypath.service` 仅监听 `127.0.0.1:8000` 并开启本机代理头信任，环境文件 `0600` 隔离且默认 `MP_REMOTE_ENABLED=0`；Nginx 模板强制 TLS 1.2/1.3、HSTS、安全头与 21 MiB 请求体上限，并对 `/api/v1/` 及 SSE 问答流关闭缓冲。新增 `deploy/capacity.py` 精确校核 V3.3 表 4-2 十进制容量（试点 13.50/17.55 GB，三年 236.40/307.32 GB，独立全备另计）并支持脱敏数据库体积实测；新增 `deploy/availability.py` 及每分钟 systemd 定时器，以隔离账号闭环探测题卡查看、提交与结果一致性，将漏测与超时全部计为失败并强制输出 `certifiesAnnualTarget: false`，严格区分短期观测窗口与年度 99% 目标。

part2 实施 Agent 通过 `tests/deploy/test_m5_ops.py`、`tests/server/test_backup.py` 与 `tests/server/reports/test_recovery.py`（17/17 通过）完成离线安全、并发去重、事务回滚、容量与两轮恢复自动化核验。随后在 `d343906` 应用与构建上串行实测 P2 两档并发交卷（100/10 试点 100/100 样本，P95 159.4 ms / 最大 161.4 ms；300/30 推广 300/300 样本，P95 625.5 ms / 最大 925.9 ms，均零失败零超时且落库一致）、本机 `TLSv1.3` HTTPS、迭代一/二 CLI 恢复与 FTS5 排旧，以及北京时间 19:08～19:10 连续 3 分钟实时可用性观测（3/3，强制标注 `certifiesAnnualTarget: false`）。真实 Linux 宿主机 systemd/Nginx 公网 CA 部署与年度 99% 连续监测仍列为环境差异未验证项，详见[部署与运维手册](../deploy/README.md)与[验证记录](../evidence/M5/DEV-014/verification.md)。

### DEV-015

[#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15)　评测检索、模型与 OCR 质量，验证服务降级 · [交付条件](tasks.md#dev-015)

默认维持离线运行（`MP_REMOTE_ENABLED=0`）、无权重 512 维词元向量、SQLite FTS5 与系统 Tesseract，不下载或启动本地大模型。M3 获准执行的 DeepSeek 探针仅作为历史功能样本；因本机 `.local/evaluation.sqlite3` 额度锁定在 21/21，M4/M5 未再发起付费调用，P4（20 问）与 P5（教练/地图各 20 次）的真实模型计时诚实记为未验证，同时保留 `--deepseek` 与单账号 ≥7 秒间隔的复跑入口。

严格区分离线技术机制核验与真实教学质量抽检。已在真实 FastAPI 生产装配与临时 SQLite 上补齐 M5 综合质量治理与 V3.3 表 5-1 外部依赖全面降级测试（7/7 通过），并在 `d343906` 上串行完成 P3 全量实测（10,000 份 × 50 段 = 500,000 生效向量，原件首字节 P95 2.028 ms / 最大 2.147 ms，30 问检索 P95 959.849 ms / 最大 966.512 ms，跨班/换版/故障/在途撤权控制项全通过）、P6 真实 Chrome + Tesseract 20 张合成题图实测（P95 214.0 ms / 最大 214.1 ms，零失败零超时）及 P4/P5 离线 `--smoke` 工具自检（均标记 `test-double` 不计达标）。教师确认抽检样本量当前为 0（待教师确认），手写与真实拍照题图及付费模型 P4/P5 20 轮计时仍列为未验证项。见[质量治理与降级说明](ai-quality.md)、[综合降级测试](../tests/integration/test_m5_quality_degradation.py)和[验证记录](../evidence/M5/DEV-015/verification.md)。
