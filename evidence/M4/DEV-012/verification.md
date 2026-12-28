# DEV-012 · 错题、题图校对与同类题验收

2026-12-28，[Issue 12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12)。覆盖 UC-03、UC-04、UC-14、UC-15、BR-13、T-ERR、T-HW、T-REV。M3 基线 `30f4da5`，工作包代码 `89720ee`。part3 开发 Agent 与同类题、Web 错题本、检索工具专项协作。part1、独立数据与体验验收 Agent 交叉检查。样例、浏览器账号和题图均为合成输入。

## 复验条件与入口

macOS arm64、Python 3.11.15、SQLite 3.53.1、已安装的 Tesseract。使用锁定依赖，未使用生产资料与账号。常规测试使用独立临时库、冻结时钟和外部服务替身，目录、题库、归属、作答、排期、修订和回滚使用真实业务代码。完整 M4 应同时装配 DEV-010 迁移 010、DEV-011 路由和本包迁移 011。

~~~sh
.venv/bin/python -m pytest -q tests/learning/mistakes
.venv/bin/python -m pytest -q tests/server/test_review.py tests/server/test_transactions.py
.venv/bin/python -m pytest -q tests/performance/search
npm --prefix web test -- --maxWorkers=1 mistakes
.venv/bin/ruff check learning/mistakes tests/learning/mistakes server/assessment server/review/schedule.py
~~~

上面是合并后的复验命令。开发期分批运行受影响用例，Web 专项使用包含 `mistakes` 的临时 Vitest 配置。以下数量有交叉，不能相加作为同一候选的完整测试数。

## 业务验证与修复

| 受测版本或范围 | 结果 |
| --- | --- |
| `2dee6b2` 确认与轮次 | 6 项 HTTP 与 5 项事务测试通过。首次确认、第一版与第 1 轮共同保存。重复确认沿用标识且不新增。8 路同答重发只计一次，另开新题保留原答。答对进一轮，答错回到第 1 轮并保留累计次数，开放题只保存作答。 |
| `18db38d` 题图与分类 | 16 项离线测试通过。模拟服务超时、未获图像外发许可、误识别、识别中退班、模型故障及非法分类。超时后原图仍可回查，人工修正稿重访不再次识别。另用真实 Tesseract 处理一张 10,819 字节合成英文 PNG，TestClient 从提交到回填响应 0.238 秒，原图字节一致。标题中的 scheduler 正确，第二行的 A ready 漏掉一个空格，需人工校对。该样本不用于 P6 达标判断。 |
| 同类题专项 `80ebe1a` | 先用真实课程教师题，数量足够时不构造模型调用。合成模型输出验证缺额补题、第二次求解不见初答、冲突丢弃与有限重试、显式泄题拒绝、途中新增限制、越权、报错停推和修订后恢复。曾对教师题纠正越权返回状态冲突，现先核验权限并拒绝。测试替身不能证明真实教师或模型正确率。 |
| `d165819` 来源重访 | 独立数据复核发现错题从甲点改到受限乙点、练习后改回甲点会提前开放旧卡解析。改为复核原作业、首个来源、当前点和卡片签发点。3 条定向测试通过。原反例重放中，改点响应及按旧标识重发均不显示答案，延长后的新截止才开放。删除保留个人排期，有同点普通历史题可复习；受限或无题时提示回到该点完成可判分题。 |
| `6623d96` Web 校对 | Web 专项开发版 18 项单测与定向类型检查通过。独立 Chrome 复核发现已选知识点时点击“手动分类”会把同位置的按钮变为提交按钮。拆分两个阶段的按钮节点，编辑器 7 项定向回归通过。复核鼠标选择后取消、键盘选择均为 0 次 PUT，明确保存才有 1 次 PUT。375×812 下两道教师题切换保留草稿，答对进轮和答错重置均符合预期。 |
| `c326fb8` 跨端样例 | [作业来源和重放序列](../../../fixtures/m5/mistake-replay.json)定向回归通过。原答错误，进入独立练习后答对。原截止与最新截止均重发相同标识，快照和轮次不变，只有解析可见性变化。 |
| `89720ee` 静默写入失败 | part1 在 `d165819` 的 51 项错题测试及两条自编测试后，以 SQLite `RAISE(IGNORE)` 发现下一轮未写入却返回成功。现在逐项检查必须写入一行的记录，保留允许无变化的正常路径。轮次、排期和提交三组 48 项通过，另 3 项题图与改期定向通过。独立复验中，第 2 轮写入被忽略时返回 503，所有表保持原快照。移除故障后 4 路重发只判分、结转一次，跨用户访问拒绝。 |

## P3 小样本

专项 `eb3c31c` 在独立回环 HTTP 服务中运行 `.venv/bin/python -m tools.performance.search --documents 30`，另有 9 项离线工具测试通过。每份 50 段，共 1,500 段真实入库及词元向量，每项预热 5 次。原始结果只移除无关的本机磁盘剩余空间，保留[逐条数据与统计](p3-sample.json)。

| 操作 | 样本 | P95 | 单次最大 | 失败 / 超时 / 降级 |
| --- | ---: | ---: | ---: | ---: |
| 原件首字节 | 30 | 2.275 ms | 2.328 ms | 0 / 0 / 0 |
| 前四个可用片段 | 30 | 8.487 ms | 8.803 ms | 0 / 0 / 0 |

故障另测。编码不可用与等待超过两秒均回退关键词，检索器异常返回 503。跨班、旧版、查询过程中退班及无关问题均检查。临时库和服务已释放。本次未执行 1 万份、50 万段的全量测量，未证明正式 HTTPS、两组设备、网络带宽和时延条件达标。

## 交接与限制

- [学生操作与权限接口](../../../contracts/m4-mistakes.md)、[模块说明](../../../learning/mistakes/README.md)、[同类题测试](../../../tests/learning/mistakes/test_similar_flow.py)与[检索计时说明](../../../tools/performance/search/README.md)可复现。错因按首次确认时间落入统计期，期末取当时已保存的最新修订。
- M4 主集成维护 `tools/performance/learning/README.md`。P4、P5 分别使用 tutor、coach 与 map 页面计时。P6 通过 `samples.make_images(new_directory)` 生成 5 张预热及 20 张正式用英文印刷题图，运行 `.venv/bin/python -m tools.performance.learning --scenario ocr --out .local/p6.json`。外部服务故障注入见 `tests/integration/test_m4_resilience.py`，浏览器流程见 `web/e2e/teaching/m4-mistakes.spec.ts`。
- 本包未向 DeepSeek、微信或外部 OCR 发出真实请求，未自行运行浏览器压力或大规模验收。实际付费模型、手写与实拍题图、教师抽检和移动设备仍需单独记录。教师样例应先确认使用范围、去标识与授权。自动检查覆盖已知题面、答案、解析和受限来源，不保证识别任意自然语言改述。
