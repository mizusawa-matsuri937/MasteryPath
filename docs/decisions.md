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

### DEV-006

[#6](https://github.com/mizusawa-matsuri937/MasteryPath/issues/6)　接入地图生成、资料问答与可恢复的 AI 教练 · [交付条件](tasks.md#dev-006)

### DEV-007

[#7](https://github.com/mizusawa-matsuri937/MasteryPath/issues/7)　搭建教师、学生与管理员的 Web 工作区 · [交付条件](tasks.md#dev-007)

### DEV-008

[#8](https://github.com/mizusawa-matsuri937/MasteryPath/issues/8)　实现账号、课程成员、配置与审计服务 · [交付条件](tasks.md#dev-008)

### DEV-009

[#9](https://github.com/mizusawa-matsuri937/MasteryPath/issues/9)　交付课程题库、课程资料与作业期限控制 · [交付条件](tasks.md#dev-009)

### DEV-010

[#10](https://github.com/mizusawa-matsuri937/MasteryPath/issues/10)　实现微信小程序学习、登录与到期摘要 · [交付条件](tasks.md#dev-010)

### DEV-011

[#11](https://github.com/mizusawa-matsuri937/MasteryPath/issues/11)　实现个人与班级学情统计、Web 报告和 PDF 导出 · [交付条件](tasks.md#dev-011)

### DEV-012

[#12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12)　实现错题录入、人工校对与同类题练习 · [交付条件](tasks.md#dev-012)

### DEV-013

[#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13)　验证用户端全流程，整理使用手册与三人演示 · [交付条件](tasks.md#dev-013)

### DEV-014

[#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14)　验证部署、并发交卷、权限与备份恢复 · [交付条件](tasks.md#dev-014)

### DEV-015

[#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15)　评测检索、模型与 OCR 质量，验证服务降级 · [交付条件](tasks.md#dev-015)
