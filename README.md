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

macOS 也可以双击 [Start-MasteryPath.command](Start-MasteryPath.command)。启动器会安装锁定依赖、构建界面。已配置开发机密钥时使用 DeepSeek API，否则离线运行。需要完全离线学习可指定 `--llm off`。按 Ctrl+C 同时结束本次启动的进程。需要分步构建时，依次运行 `make setup`、`make build`、`make start`。

打开 [本机学习空间](http://127.0.0.1:8000)。开发调试可分别在两个终端执行 `make dev` 和 `make web`，浏览器跟随 Vite 显示的地址。默认数据库在 `.local/masterypath.sqlite3`，可用 `MP_DB` 指向独立路径。首次启动自动迁移，后续升级前先备份。开发服务仅监听回环地址，公网部署需配置 HTTPS。

1. 在首页写入「操作系统」并创建路径。点「添加模块」，输入「进程管理」后按 Enter，填写「进程调度」，保存修改。
2. 新建「我的讲义」资料库，确认关联，上传 [示例笔记](fixtures/example.md) 或 [文本](fixtures/example.txt)。
3. 回到路径选择知识点并检索。执行 `python3 tools/make_handouts.py` 后，可上传 `.local/handouts/v1/lecture.pdf`，用 `scheduler` 查到第 8 页。选择「替换」并上传 v3 同名文件，新检索指向第 10 页，版本记录仍能查到原第 8 页。
4. 在知识点下选择「向导师提问」，问「进程进入就绪队列后要等待什么？」。打开回答下方的引用核对出处。模型不可用时，仍可读取命中的原文片段，检索与生成的状态分别显示。
5. 选择「题卡练习」→「自建自测卡」，填写题干「先来先服务的英文缩写是什么？」和标准答案 FCFS。提交 RR，查看反馈和十分钟后的复习时间。刷新后可在记录里继续查看。点击「再练一次」会签发新题卡。
6. 模型就绪后，试用「重新生成地图」并检查差异。进入「学习教练」，从讲解走到出题，刷新后继续原题。答题前可核对题源，题意或答案有误时使用「题目报错」。

首访由服务器签发个人会话。选择「登录 / 注册」可创建普通账号。登录后若提示可关联访客空间，请核对归属后再确认。已有学习记录的两个空间不会自动合并。清除 Cookie 或换设备后不能仅凭路径名称认领访客数据。原件、登录信息和持久化数据只放在本地或受控环境。仅上传有使用权的资料。

## 体验教学班

运行 `python3 tools/launch.py --demo --open`，macOS 也可双击 [Start-MasteryPath-Demo.command](Start-MasteryPath-Demo.command)。演练模式默认关闭计费服务，即使开发机已配置密钥。仅在授权后显式增加 `--llm deepseek` 才会启用。每次新建一组独立的演练数据，账号说明保存在终端提示的本地文件内。普通实例已运行时，先关停它或指定 `--port 8010`，用独立浏览器配置隔离两个站点的 Cookie。

1. 以学习者 01 登录，打开「操作系统复习」，进入已到期知识点。再从「我的课程」进入「操作系统原理」的「调度策略与时间片」作业，交一题后查看当前提示和延期记录。
2. 在另一浏览器配置中以教师身份进入同一班。可在「班级成员」展示邀请码，上传合成讲义，或下载[题库模板](fixtures/m3/README.md)后预检、确认和发布作业。课程助教能维护目录及题库，不能发布作业。
3. 使用管理员身份在「系统管理」核对学习者 06 的待审申请、调整参数、查阅审计记录。演练库只含合成记录。请在投屏前关闭账号文件。

使用已存在的演练库时，把 `MP_DB` 指向该次目录中的 `rehearsal.sqlite3`，以普通启动命令打开。新建正式环境请按[身份与课程管理](server/identity/README.md)私下初始化管理员。服务没有默认管理员口令。教学资料与证明只用获准内容，公网运行需要配置 HTTPS。

## 查看报告，练习错题

1. 以演练账号学习者 01 登录，在「学习报告」选择「操作系统原理」和近 7 天。核对期末掌握度、已到期轮次与复习完成率，点「导出 PDF」。需要中文字体时见[报告配置](server/reports/README.md)。
2. 打开「错题本」，核对进程状态转换的修订记录。点击「练习同类题」，先选用课程里的教师题。对照反馈和新的练习轮次。也可以从课程提问或题卡带入错题，用照片或手工方式校对，确认后才建档。
3. 教师在主班和研讨小班之间切换。主班有 6 位学生，研讨班只有 4 位，细项不足 5 人时会隐藏。建议生成与日常统计分开，模型不可用仍能看报告。

## 微信小程序

原生工程见 [miniprogram/](miniprogram/README.md)。只预览外观可执行 `python3 tools/wechat.py prepare --tourist`。登录联调在本人终端使用测试号。关闭已占用 8000 端口的测试服务后按以下顺序执行。

~~~sh
python3 tools/wechat.py configure
python3 tools/wechat.py prepare
.venv/bin/python tools/wechat.py serve --demo
~~~

将第二条命令打印的独立副本目录导入已登录的微信开发者工具。凭据仅供服务端换证，客户端只带 AppID。第三条命令在本机建立临时教学班，关闭付费生成与消息投递。可用微信登录新建临时档案，也可先用演练库已有账号登录再关联。手机无法通过自身回环地址访问电脑，真实设备需使用可达的已授权 HTTPS 域名，再以 `prepare --api https://站点域名/api/v1` 构建。没有可用订阅模板时仍可查看复习清单。详见[微信后端](server/wechat/README.md)。

## 模型、检索和 OCR

无模型时可手动编辑地图、上传文本 PDF、Markdown 与 TXT，并使用本地词元向量检索。扫描页需先确认。要在本机执行 OCR，安装 Tesseract 及 `chi_sim`、`eng` 语言包。未启用外发时不会调用云端服务。模型停用时，既有练习、自建自测卡、历史和复习清单仍可用。

生成服务使用 [DeepSeek 官方接口](https://api-docs.deepseek.com/zh-cn/)，启动器不会下载或启动推理权重。在本人终端执行下列第一条命令，按提示输入密钥，或在 macOS 双击 [Configure-DeepSeek.command](Configure-DeepSeek.command)。密钥保存在 Git 忽略的本机文件内，权限为 0600，未加密。切勿把密钥粘贴到命令、聊天、前端或截图中。第二条命令开启收费服务，普通启动器也会自动识别配置。部署时由服务端运行环境提供凭据。

~~~sh
python3 tools/serve.py configure-deepseek
python3 tools/launch.py --llm deepseek --open
~~~

模型仅用于允许外发的去标识内容。首次使用请先核对[外发、检索与 OCR 边界](learning/providers/README.md)。不同编码器的旧索引会退回关键词匹配，旧引用仍按原版本回查。M1、M2 的模型记录描述当时的测试环境。

## 复跑验证

~~~sh
make test
python3 tools/make_handouts.py
.venv/bin/python tools/smoke_space.py
.venv/bin/python tools/check_browser.py --rehearsal
~~~

`make test` 检查仓库、后端、资料处理、集成和 Web 组件。重启脚本使用独立数据库和临时端口。浏览器测试使用本机 Google Chrome，可通过 `MP_CHROME_PATH` 指定可执行文件。脚本会分别启动样例、真实应用与固定时间的测试实例，生成合成讲义并使用临时数据库。请勿在生产环境执行测试。

上述命令不启用计费的生成服务。以下命令仅用于另行授权的合成数据验证。首次用 `init` 设置获准的请求次数上限，将 `N` 替换为授权数量，已有计数时跳过初始化。多个进程和工作目录须用 `MP_EVAL_LEDGER` 指向同一个计数文件，可用 `MP_DEEPSEEK_KEY_FILE` 指定本机密钥文件路径。失败、重试、查询型号均计次。上限约束的是验收脚本中的请求数，日常使用和提供商账单由使用者另行管理。

~~~sh
.venv/bin/python -m tools.deepseek init --limit N
.venv/bin/python -m tools.deepseek status
.venv/bin/python tools/smoke_learning.py --deepseek
.venv/bin/python -m tests.learning.course.probe --deepseek
.venv/bin/python tools/check_browser.py --deepseek --screenshots
~~~

含完整 Git 历史时，运行 `.venv/bin/python tools/smoke_upgrade.py` 可在独立数据库上从已发布的 M2 版本升级并验证旧空间归属。

[微信](contracts/m4-wechat.md)、[报告](contracts/m4-reports.md)和[错题](contracts/m4-mistakes.md)提供跨端调用说明。[课程与账号](contracts/m3.md)说明课程角色、作业与教师题库。[学习接口](contracts/m2.md)列出签发、提交、流式问答和教练事件。[Linux 部署与运维](deploy/README.md)与[备份与恢复](deploy/backup.md)说明 HTTPS、每分钟可用性探针、容量核对、每日快照与两轮恢复操作。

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
| [architecture-s1-s7.md](docs/architecture-s1-s7.md) | 查 S1～S7 子系统调用、接口契约、事务边界与 11 个迁移表约束 |
| [tasks.md](docs/tasks.md) | 查 15 项工作包、独立测试、集成检查及下一阶段输入 |
| [decisions.md](docs/decisions.md) | 记录各 Issue 的取舍、交接与复核依据 |
| [user-manual.md](docs/user-manual.md) | 安装、启动、角色可见范围与跨端操作手册 |
| [defense.md](docs/defense.md) | 三人答辩演示脚本、角色切换顺序、截图索引与未验证清单 |
| [ai-quality.md](docs/ai-quality.md) | AI 质量治理、21/21 额度边界、教师抽检口径与表 5-1 降级矩阵 |
| [deploy/README.md](deploy/README.md) | Linux 部署、HTTPS、可用性探针、容量核对与升级恢复手册 |
| [evidence](evidence/README.md) | 提交可复现的测试记录与阶段结论 |
