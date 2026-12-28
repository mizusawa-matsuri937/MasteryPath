# DEV-006 · 地图草稿、导师问答和教练运行

2026-12-28，由 part3 开发 Agent 和教练专项开发 Agent 协作实现。对应 [#6](https://github.com/mizusawa-matsuri937/MasteryPath/issues/6)、UC-02、03、05（含 06）、07、08，覆盖 T-PATH、T-REF、T-COACH。M1 从 `b54dbcb` 交接，公共依赖为 `5ef447b`。本包代码和合成样例为 `2521ea5`，其中教练实现与跨事务回归来自 `73c09ef`。

## 独立与联合验证

macOS arm64，Python 3.12.14、SQLite 3.53.4、pytest 9.2.0、FastAPI 0.169.1。使用临时目录和空库。以下命令按提交复现，测试不会访问付费服务。

~~~sh
dest=$(mktemp -d)
git archive 2521ea5 | tar -xf - -C "$dest"
git archive 5eb2571 server tests/server deploy | tar -xf - -C "$dest"
cd "$dest"
uv sync --frozen --python 3.12
python3 tools/check.py
.venv/bin/python -m ruff check learning tests/learning
.venv/bin/python -m pytest -q tests/learning/tutor tests/learning/test_coach_state.py
.venv/bin/python -m pytest -q tests/learning tests/integration tests/server
.venv/bin/python -m tests.learning.tutor.probe_correction
~~~

独立 41 项通过，其中 29 项导师、草稿和模板测试，12 项教练状态及观察约束测试。测试用例显式注入模型与最小作答读口，使用真实 SQLite 和资料引擎。教练单测早期漏接补确认端口，独立分支上 1 项失败。补齐合成事件回执并分别断言首次观察与补确认时刻，复测通过。

用 DEV-005 的 `5eb2571` 在临时树装配 003、004、005 迁移、真实题卡和复习服务后，执行完整 Python 联合测试共 212 项通过，其中学习模块 132、集成 10、服务端 70。18 项教练流程测试走真实 HTTP 应用、签发、提交和 SQLite，模型输出为可控替身。命令均退出 0。首次临时装配遗漏 deploy 目录引起收集错误，按以上命令装配后重跑通过。本包分支不单独启动含作答服务的应用，独立与组合测试数量有包含关系。

| 范围 | 核查和修复结果 |
| --- | --- |
| 地图与默认选点 | 模块 3～6 个，每模块 2～5 点。拒绝空白、错误类型、伪造节点 ID、重复模块和过期编辑。草稿不修改已保存地图，同名唯一匹配才保留 ID。排序遵循个人掌握度和目录次序，全达标时要求自选。 |
| 资料、出处及上下文 | 原第 8 页仍可查，新检索使用第 10 页。失权、原件缺失或归属变化隐藏来源。核验全部送入模型的片段和前轮依赖，单独登记有效引用。20 对最近消息仅供 30 天内使用，22 轮历史在窗口过期后仍可查。 |
| 断流和降级 | 跨包数字引用重组后检查，虚构编号不产生引用。首次超时且没有正文时重试一次。仍失败时仅展示授权片段或提示不可用。中途断线保留问题与未完成状态。未命中、检索故障及未引用各有提示。 |
| 教练与提交 | 同一人同一范围同一点仅一项活跃。原题恢复与重发不计步，第 12 步出题等待保存，优先三错、再达标、再步满。开放题不清零连错。未保存、重复、旧运行和不匹配的观察无效。回执失败后只补同步。 |
| 限流与故障 | 问答和主动教练动作共用数据库里的 60 秒窗口。第 11 次被拒绝，恰到 60 秒移除最早请求。限流不阻止提交、恢复、等待原题和停止。外部调用在写事务之外，主动停止后迟到结果不生效。 |
| 题目报错 | 报错、停推和等待题失效同事务。完全相同的生成题复用版本且分别签发作答标识。无权账号不可纠正。错误修订或模型不可用时仍停推，独立求解通过后新版本可重练，已交作答保留旧依据。 |
| M3 模板 | 生成并重开 Excel 模板，核对首行十列、三类合成题、题型下拉、冻结首行、无宏和外链，检查渲染预览。无课程个人信息。 |

## 真实本机推理

依[本机服务说明](../../../tools/local_models/README.md)启动 llama.cpp b13743、Qwen3-4B-Instruct-2507 Q4_K_M 和 BGE-small-zh-v1.5 F16。以下是合成内容的功能探针。单个时延只反映本机应用链路，未包含真实浏览器渲染。

~~~sh
.venv/bin/python -m tests.learning.tutor.probe
.venv/bin/python -m tests.learning.tutor.probe_grounding
.venv/bin/python -m tests.learning.tutor.probe_correction --qwen
.venv/bin/python -m tests.learning.test_coach_flow
~~~

- 在 `db53c55` 与 `5eb2571` 组合上，3 模块地图耗时约 4.56 秒。导师返回 22 字、17 次增量、1 个可查原文的引用和结束事件。单选、简答、开放题分别返回 201。本人报错后，错误答案复核冲突、正确修订复核恢复、新发作答及旧版保留均实测通过。之后 `2e482c1` 仅收紧失权时的错误事件，`2521ea5` 更新单测和交接。三次真实探针退出 0。
- 教练专项开发 Agent 在同一教练代码 `73c09ef`、学习服务 `2537989` 与 `5eb2571` 的组合上实测了讲解、出题、重启恢复、同答重发、观察一次。另一个 6 步合成运行依次讲解、出题、讲解、出题、提示、出题，第三次答错后停止并记录 THREE_WRONG。三道题的四个选项均使用对象格式。首版存在连续多步不出题、重复题干和选项数组格式错误，调整动作选择、题型上下文与提示结构后复测。
- 首轮合成讲义测试曾出现模型自行补充不成立的例子。改为只依据当前资料、未要求不举例。两个[反例对照](../../../tests/learning/tutor/grounding.json)分别复测进程就绪和借阅天数，输出与所附片段一致。仅核验当前两例。教练题目中调度抢占条件等仍须教师核查，不能由模型一致性推断实际正确率。

## 非作者复核及后续交接

- 集成联调发现引用名称与事件名参数冲突，曾在引用事件中断。将事件名限定为位置参数，新增完整 citation 至 done 回归及真实模型重测。
- 独立数据复核指出未附标号的回答可能把失效资料带入下轮、同题不同版本可能绕开停推。已修复并复核两轮继承、外发阻断、下架及原件移除，确认同题版本复用且新作答标识不同。
- part2 复核指出中途失权不能沿用普通断流提示。新增解除资料库关联、会话过期、路径改属三种变化及同步断流，共六组通过，均返回前端可识别的遮蔽错误码。
- M3 输入为[合成题库](../../../fixtures/m3/question-bank-template.xlsx)、[生成脚本](../../../fixtures/m3/build-question-bank.mjs)、[权限与延期样例](../../../fixtures/m3/learning-policy.json)和[接入口径](../../../fixtures/m3/README.md)。应用使用已提交模板。重制工作簿需要提供 `@oai/artifact-tool` 的 Node 环境。
- M2 使用私人路径，无作业策略时拒绝作业请求。跨课程角色、受限答案、DeepSeek、云端 OCR、P3～P6 与教师确认样例尚未在本工作包验收。阶段候选和复核结论由 M2 联调记录汇总。

## 补充复核 · 同题不同提示的报错范围

独立需求审查 Agent 发现两张 AI 题题干、选项和错误判分依据相同，但提示不同会产生两个版本。报错一个版本后，另一个仍可经重练和到期复习下发。原先按题干停推也阻止了已修订答案的新候选。用合成输入复现后在 `3d44875` 修正，依赖 DEV-005 的 `retire_related` 接口。

~~~sh
dest=$(mktemp -d)
git archive b80566b | tar -xf - -C "$dest"
git archive 7411094 server tests/server deploy fixtures/m3/assessment.json | tar -xf - -C "$dest"
git archive 3d44875 learning/tutor/identity.py learning/tutor/cards.py learning/tutor/reports.py tests/learning/test_generated_reports.py | tar -xf - -C "$dest"
cd "$dest"
uv sync --frozen --python 3.12
.venv/bin/python -m pytest -q
.venv/bin/python -m tests.learning.tutor.probe_correction
.venv/bin/python -m ruff check learning/tutor tests/learning/test_generated_reports.py
.venv/bin/python tools/check.py
~~~

Python 3.12.14 新环境，整树 271 项通过。以上命令均退出 0。三项[新增回归](../../../tests/learning/test_generated_reports.py)仅替换模型输出，使用真实 FastAPI、SQLite、判分、教练与排期。part2 开发 Agent 另行复跑三项，独立需求审查 Agent 复验原始反例，均通过。

- 同一私人范围和知识点内，按题型、题干、标签与选项对应关系、标准答案归并 AI 题。不同的提示和解析保留各自历史，单选标签与对应正文视作同一答案。报错后两张原题重练及到期练习全部返回 409，等待中的教练题转为失效，不影响其他题和自测卡。
- 修订冲突时继续停推。独立复核通过后，原版本共同指向新版本。正确候选返回 201 并使用经审核的解析，原错误判据仍拒绝。再次报错、再次修订后，最初两张题的重练均指向最新版本，旧作答重发仍是首次保存的结果。
- 在第二条替代关系写入时注入失败，整个事务回滚。两张原卡仍停推，没有遗留已启用的新版本。移除故障后可正常复核。
