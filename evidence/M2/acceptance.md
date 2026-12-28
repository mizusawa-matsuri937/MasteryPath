# M2 · 迭代一个人学习闭环

2026-12-28。候选 `92da8da84936a82dcfe75f36f07bef84f8d1cd44`，相对 `c1ac096` 仅调整交接样例与跨文件回归。按[阶段条件](../../docs/tasks.md#m2)验证。三个工作包由开发 Agent 轮换复核，另安排独立的需求、数据、体验和集成验收。以下结论没有替代教师评价或人工签字。

| 工作包与验收范围 | 功能分支与交叉复核 |
| --- | --- |
| [DEV-004](DEV-004/verification.md) · 地图差异、问答、题卡和复习 | [#23](https://github.com/mizusawa-matsuri937/MasteryPath/pull/23)，part1 与题卡专项实施，part2 复核 |
| [DEV-005](DEV-005/verification.md) · 判分、进度、历史及恢复 | [#22](https://github.com/mizusawa-matsuri937/MasteryPath/pull/22)，part2 实施，part3 复核 |
| [DEV-006](DEV-006/verification.md) · 地图生成、导师、教练与纠错 | [#20](https://github.com/mizusawa-matsuri937/MasteryPath/pull/20) 和[修正 #21](https://github.com/mizusawa-matsuri937/MasteryPath/pull/21)，part3 与教练专项实施，part1 和独立需求审查复核 |

## 复验方法

Apple Silicon、macOS 26.5.1、Python 3.12.14、SQLite 3.53.4、Node 24.22.0、npm 11.19.1、Chrome 159。合成讲义和个人记录。先按[本机模型说明](../../tools/local_models/README.md)单独启动 llama.cpp b13743、Qwen3-4B-Instruct-2507 Q4_K_M 和 BGE-small-zh-v1.5 F16，安装 Tesseract 与中英语言包。测试不使用外部密钥。

~~~sh
dest=$(mktemp -d)
git archive 92da8da | tar -xf - -C "$dest"
cd "$dest"
python3 tools/check_public.py --archive .
UV_PYTHON=3.12 make setup
make build
make migrate
make migrate
python3 tools/make_handouts.py
make test
.venv/bin/python tools/smoke_space.py
.venv/bin/python -m tests.learning.probe --bge --qwen --tesseract
.venv/bin/python tools/smoke_space.py --bge
.venv/bin/python tools/smoke_learning.py
.venv/bin/python -m tests.learning.tutor.probe_grounding
.venv/bin/python -m tests.learning.tutor.probe_correction --qwen
.venv/bin/python tools/check_browser.py --models --screenshots
~~~

## 迭代验收

| 场景 | 执行结果 |
| --- | --- |
| 安装与回归 | 从空目录解包，扫描 234 个文件，186 个本地链接，001～005 迁移重复执行无变更。276 项 Python、51 项 Vitest 通过。 |
| T-PATH、T-REF | 真实上传、生成地图待确认、修改并保存，引用带原件和位置。换版后当前检索从第 8 页切至第 10 页，旧引用仍回查第 8 页。删除原件、撤销授权时隐藏。断向量后同范围关键词检索，补建不复活下架版本。 |
| T-REV | 以真实有效作答建立 70% 初值。北京时间 19:00 再答错变为 60%，19:09 无任务，19:10 仅本人一项。答对后 80%，次日同刻再答对后间隔六天。表 3-1 四组用例按首次实际到期与完成轮次重算。 |
| 作答事务 | 30 路同答只计一次，异答冲突，主动重练签新标识。六个写入位置注入中止，事务前后逐表一致，故障移除后可重发。开放题只留记录。M2 的条件性错题轮次使用测试端口，M4 再验证实际错题表。 |
| T-COACH | 本机模型讲解和出题，重启仍保留等待题，保存后仅观察一次。用控制动作和模型输出构造第 12 步出题，验证原题可答、三错优先、达标先于步满，观察失败可补。限流第 11 次拒绝，但交卷不受限。 |
| 备份和升级 | 从 001、002 的原空间迁移并回查原件。测试十个模拟日，保留最近七份。真实在线备份恢复至另一新库，重启且不启用模型，原作答、进度、排期、引用和教练状态一致。定时器提供安装模板，本机未安装系统服务。 |

## 独立复核及修复

- 早期联调出现文件名与 SSE 事件名参数冲突，已按位置传参并验证完整 citation → done。独立数据复核发现无标记回答可能沿用已失效片段，现保存所有依赖并在下一轮重验。会话失效、解除关联与模型断开同时发生时优先隐藏内容，关闭已打开的引用。
- 不同提示语的同题副本曾绕过停推。按同一人、范围、知识点与判据同时暂停，修订后共用已核准版本。核查冲突、记录失败、重复复核和下一轮复习，旧答快照没有改写。教练已交题可独立重练，新轮不推进原教练。纠正题面后快速输入不再失焦。
- 原先公式下标会被误当出处。新增跨包、连续引文、公式、数组、代码及网址回归。独立浏览器检查 `f[n]=x[0]+x[1]` 保留，合法出处可回看，虚构编号清除。停用点可读历史，三个标签没有额外写请求。
- 主验收前，临时装配曾缺少题库工作簿、生成讲义。补齐完整仓库归档及自动生成合成讲义后复验。初版 `8c9c58d` 完成全套验证和 [Ubuntu CI](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52258902432)。独立复核检出[旧版 KaTeX 公告](https://github.com/advisories/GHSA-238p-pmpm-9mq7)，升级到 0.19.4，保留严格排版选项，重新构建。依赖审计未再列出已知问题。
- 依赖更新后 `c1ac096` 独立实测定积分与四类数学输入、同源字体、提交和重载，另通过 [Linux 回归](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52259255571)。交接检查发现同一标识被用于单选与简答，`92da8da` 为两者分配不同题版和作答标识，新增跨文件断言。独立验收重跑三组交接与恢复验证，从真实 M1 版本升级，另在第 12 步保存后注入观察失败，在线备份重启补观察，保留 12 步、4 作答、3 轮次及 4 次观察。三错停止且待投递归零。
- 最终提交上的两次回环 HTTP 问答首字分别 0.495、0.475 秒，完整返回 0.714、0.697 秒。真实模型两条资料反例对照中，就绪任务、蓝标图书借期十四天均可由命中片段核对。纠错冲突保留、重新复算通过、旧版保留和新题交卷已测。这些是合成样本功能探针，未计入 P4 或教师确认质量结果。

## 交接与结论

- part1 交付[工作区组件及运行方式](../../web/README.md)、[身份与期限反馈](../../fixtures/m3/web.json)及 Chrome 脚本。选取 `web/tests/handoff3.test.ts` 可核对三个交接样例。
- part2 交付[归属与事务](../../server/assessment/README.md)、[课程与权限样例](../../fixtures/m3/assessment.json)、[备份恢复](../../deploy/backup.md)。仅在持有旧会话、验证目标账号、明确确认且无冲突时关联旧空间。升级前核对快照来源、时刻和后续写入差异。
- part3 交付[合成题库与生成器](../../fixtures/m3/README.md)和[延期前后权限时点](../../fixtures/m3/learning-policy.json)。[M3 接口](../../contracts/m3.md)区分任课、授权助教和学生。正式授课前需由教师确认课程、学期、开始和截止时刻、提示模式、延期记录和助教权限。
- 限制包括尚未使用付费 DeepSeek、云端 OCR、非 Chrome 浏览器与实际微信环境。本地 Qwen、BGE、Tesseract 实测通过。账号、真实班级权限、错题联动及性能按后续工作包继续核验。外部服务未配置时继续提供个人学习和可用的本地记录。

**放行 M3。** 同一候选的全部复验命令退出 0。Chrome 通过 13 个合成响应场景、4 个完整实服场景、1 个固定时间流程和 2 个真模型流程。[Ubuntu 回归](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52259594108)通过。独立集成 Agent 复核实际升级、恢复与交接，未发现遗留的 M2 阻断。仅本验收说明在受测提交之后加入。
