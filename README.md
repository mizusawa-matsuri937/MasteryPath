# MasteryPath · 掌握式学习系统

学习者以知识点为单位组织资料、提问和练习。每次有效判分后，系统更新个人进度并安排复习。学习者可随时查看到期任务。教师可以布置作业，通过班级汇总了解共性难点。

[里程碑](https://github.com/mizusawa-matsuri937/MasteryPath/milestones) · [全部工作包](docs/tasks.md) · [验收记录说明](evidence/README.md) · [架构与职责](docs/design.md)

## 启动应用

在 macOS 或 Linux 上准备 Python 3.11～3.13、uv、Node 22.12+ 或 24、npm 和 Make。首次安装需联网获取锁定依赖。建议 Node 24、Python 3.12。SQLite 需启用 JSON 和 FTS5。应用账号与云端服务凭据均非首次启动条件。

~~~sh
git clone https://github.com/mizusawa-matsuri937/MasteryPath.git
cd MasteryPath
python3 tools/launch.py --open
~~~

macOS 也可以双击 [Start-MasteryPath.command](Start-MasteryPath.command)。启动器会安装锁定依赖、构建界面并只启用已就绪的本地模型。按 Ctrl+C 同时结束本次启动的进程。需要分步构建时，依次运行 `make setup`、`make build`、`make start`。

打开 [本机学习空间](http://127.0.0.1:8000)。开发调试可分别在两个终端执行 `make dev` 和 `make web`，浏览器跟随 Vite 显示的地址。默认数据库在 `.local/masterypath.sqlite3`，可用 `MP_DB` 指向独立路径。首次启动自动迁移，后续升级前先备份。开发服务仅监听回环地址，公网部署需配置 HTTPS。

1. 在首页写入「操作系统」并创建路径。点「添加模块」，输入「进程管理」后按 Enter，填写「进程调度」，保存修改。
2. 新建「我的讲义」资料库，确认关联，上传 [示例笔记](fixtures/example.md) 或 [文本](fixtures/example.txt)。
3. 回到路径选择知识点并检索。执行 `python3 tools/make_handouts.py` 后，可上传 `.local/handouts/v1/lecture.pdf`，用 `scheduler` 查到第 8 页。选择「替换」并上传 v3 同名文件，新检索指向第 10 页，版本记录仍能查到原第 8 页。
4. 在知识点下选择「向导师提问」，问「进程进入就绪队列后要等待什么？」。打开回答下方的引用核对出处。模型不可用时，仍可读取命中的原文片段，检索与生成的状态分别显示。
5. 选择「题卡练习」→「自建自测卡」，填写题干「先来先服务的英文缩写是什么？」和标准答案 FCFS。提交 RR，查看反馈和十分钟后的复习时间。刷新后可在记录里继续查看。点击「再练一次」会签发新题卡。
6. 模型就绪后，试用「重新生成地图」并检查差异。进入「学习教练」，从讲解走到出题，刷新后继续原题。答题前可核对题源，题意或答案有误时使用「题目报错」。

首访由服务器签发个人会话。选择「登录 / 注册」可创建普通账号。登录后若提示可关联访客空间，请核对归属后再确认。已有学习记录的两个空间不会自动合并。清除 Cookie 或换设备后不能仅凭路径名称认领访客数据。原件、登录信息和持久化数据只放在本地或受控环境。仅上传有使用权的资料。

## 体验教学班

运行 `python3 tools/launch.py --demo --open`，macOS 也可双击 [Start-MasteryPath-Demo.command](Start-MasteryPath-Demo.command)。每次新建一组独立的演练数据，账号说明保存在终端提示的本地文件内。普通实例已运行时，先关停它或指定 `--port 8010`，用独立浏览器配置隔离两个站点的 Cookie。

1. 以学习者 01 登录，打开「操作系统复习」，进入已到期知识点。再从「我的课程」进入「操作系统原理」的「调度策略与时间片」作业，交一题后查看当前提示和延期记录。
2. 在另一浏览器配置中以教师身份进入同一班。可在「班级成员」展示邀请码，上传合成讲义，或下载[题库模板](fixtures/m3/README.md)后预检、确认和发布作业。课程助教能维护目录及题库，不能发布作业。
3. 使用管理员身份在「系统管理」核对学习者 06 的待审申请、调整参数、查阅审计记录。演练库只含合成记录。请在投屏前关闭账号文件。

使用已存在的演练库时，把 `MP_DB` 指向该次目录中的 `rehearsal.sqlite3`，以普通启动命令打开。新建正式环境请按[身份与课程管理](server/identity/README.md)私下初始化管理员。服务没有默认管理员口令。教学资料与证明只用获准内容，公网运行需要配置 HTTPS。

## 模型、检索和 OCR

无模型时可手动编辑地图、上传文本 PDF、Markdown 与 TXT，并使用本地词元向量检索。扫描页需先确认。要在本机执行 OCR，安装 Tesseract 及 `chi_sim`、`eng` 语言包。未启用外发时不会调用云端服务。模型停用时，既有练习、自建自测卡、历史和复习清单仍可用。

Apple Silicon 开发机可按[本地模型说明](tools/local_models/README.md)获取并校验 Qwen 与 BGE。准备完毕后，可直接运行上面的启动器。需要分别管理模型与学习服务时，先停止旧实例，在仓库根目录的两个终端分别运行以下命令。

~~~sh
python3 tools/local_models/run_lab.py
~~~

~~~sh
.venv/bin/python tools/serve.py --llm local --bge
~~~

本地模型的首次下载约 2.56 GB，权重和缓存不在仓库中。不同向量模型的索引不可混用，建议用独立的 `MP_DB` 验证新配置。云端服务仅用于获准的去标识内容。支持 [DeepSeek](https://api-docs.deepseek.com/zh-cn/) 的兼容对话接口。可在个人终端运行 `python3 tools/serve.py configure-deepseek` 保存开发机配置，文件在 Git 忽略目录内，未加密。显式以 `.venv/bin/python tools/serve.py --llm deepseek` 启动才会使用该文件，调用可能产生费用。部署时由运行环境注入凭据。

## 复跑验证

~~~sh
make test
python3 tools/make_handouts.py
.venv/bin/python tools/smoke_space.py
.venv/bin/python tools/check_browser.py --rehearsal
~~~

`make test` 检查仓库、后端、资料处理、集成和 Web 组件。重启脚本使用独立数据库及临时端口，可在已启动 BGE 时增加 `--bge`。浏览器测试使用本机 Google Chrome，可通过 `MP_CHROME_PATH` 指定可执行文件。脚本会分别启动样例、真实应用与固定时间的测试实例，生成合成讲义并使用临时数据库。请勿在生产环境执行测试。

已单独启用本机 Qwen 与 BGE 时，可追加以下验证。报告与截图使用合成内容。

~~~sh
.venv/bin/python tools/smoke_learning.py
.venv/bin/python -m tests.learning.course.probe
.venv/bin/python tools/check_browser.py --models --screenshots
~~~

含完整 Git 历史时，运行 `.venv/bin/python tools/smoke_upgrade.py` 可在独立数据库上从已发布的 M2 版本升级并验证旧空间归属。

[课程与账号](contracts/m3.md)说明课程角色、作业与教师题库。[学习接口](contracts/m2.md)列出签发、提交、流式问答和教练事件。[备份与恢复](deploy/backup.md)说明每日快照、校验与恢复到新文件的操作。

## 分工与协作

| 分工 | 维护范围 | 复核方 |
| --- | --- | --- |
| [part1](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=label%3Apart1) | Web、微信小程序、用户操作与演示 | part2 |
| [part2](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=label%3Apart2) | 核心业务、数据库、权限与部署 | part3 |
| [part3](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=label%3Apart3) | 资料、智能学习与课程内容 | part1 |

按[领取与复核](docs/tasks.md#领取与复核)在独立工作区开发并提交 PR。实施和交叉复核中的 AI 工作以实际角色记录，人工验收与外部实测分别标注。

## 两次产品迭代，五个交付阶段

| 阶段 | 目标 | 按 part1、part2、part3 排列 | 联调牵头 |
| --- | --- | --- | --- |
| [M1](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/1) | 个人学习空间与资料基础 | [#1](https://github.com/mizusawa-matsuri937/MasteryPath/issues/1) · [#2](https://github.com/mizusawa-matsuri937/MasteryPath/issues/2) · [#3](https://github.com/mizusawa-matsuri937/MasteryPath/issues/3) | part2 |
| [M2](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/2) | 导师、教练与个人复习 | [#4](https://github.com/mizusawa-matsuri937/MasteryPath/issues/4) · [#5](https://github.com/mizusawa-matsuri937/MasteryPath/issues/5) · [#6](https://github.com/mizusawa-matsuri937/MasteryPath/issues/6) | part1 |
| [M3](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/3) | 账号、课程与作业权限 | [#7](https://github.com/mizusawa-matsuri937/MasteryPath/issues/7) · [#8](https://github.com/mizusawa-matsuri937/MasteryPath/issues/8) · [#9](https://github.com/mizusawa-matsuri937/MasteryPath/issues/9) | part3 |
| [M4](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/4) | 错题强化、学情报告与微信小程序 | [#10](https://github.com/mizusawa-matsuri937/MasteryPath/issues/10) · [#11](https://github.com/mizusawa-matsuri937/MasteryPath/issues/11) · [#12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12) | part2 |
| [M5](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/5) | 系统验证、部署复现与三人答辩 | [#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13) · [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14) · [#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15) | part1 |

M1～M2 完成个人学习，M3～M4 增加课程协作、错题与微信端，M5 在同一版本上验证并准备交付。各阶段从前一阶段的真实验收与交接记录取得输入。

## 开发手册

| 文件 | 适用场景 |
| --- | --- |
| [spec.md](docs/spec.md) | 查 V3.3 的 21 个用例、业务规则、10 组验收场景和 P1～P6 指标 |
| [design.md](docs/design.md) | 确认接口由谁提供、谁接入，数据由谁保存 |
| [tasks.md](docs/tasks.md) | 查 15 项工作包、独立测试、集成检查及下一阶段输入 |
| [decisions.md](docs/decisions.md) | 记录各 Issue 的取舍、交接与复核依据 |
| [evidence](evidence/README.md) | 提交可复现的测试记录与阶段结论 |
