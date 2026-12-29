# M5 集成验收记录

2026-12-28，基线为 [M4 合并版本](https://github.com/mizusawa-matsuri937/MasteryPath/pull/32) `d343906`。三项工作合并后，`41393eb` 修复复核发现的问题，`3e4c7cf` 清理未使用的导入。各项数据对应的实际版本见下表。AI 参与了编码、测试和独立复核，分工标签不能直接用来统计个人工时。

| 实施 | 变更与证据 | 非原作者复核 |
| --- | --- | --- |
| part1 · [#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13) | [PR 33](https://github.com/mizusawa-matsuri937/MasteryPath/pull/33) · [DEV-013](DEV-013/verification.md) | part2 交叉复核 |
| part2 · [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14) | [PR 34](https://github.com/mizusawa-matsuri937/MasteryPath/pull/34) · [DEV-014](DEV-014/verification.md) | part3 交叉复核 |
| part3 · [#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15) | [PR 35](https://github.com/mizusawa-matsuri937/MasteryPath/pull/35) · [DEV-015](DEV-015/verification.md) | part1 交叉复核 |

## 1. 受测环境与合规约束

- **环境**：Apple M4 Pro（12 核 CPU / 24 GB 内存），macOS 26.5.1 arm64，Python 3.11.15，SQLite 3.53.1，Node v24.22.0，npm 11.19.1，Chrome 159.0.8154.113，Tesseract 5.5.2（系统已装）。
- **模型使用范围**：全程显式离线（`MP_REMOTE_ENABLED=0`），DeepSeek 计数库锁为 **21 / 21**，M4 与 M5 **零次**调用付费 DeepSeek API；未下载或启动任何本地大模型权重，继续使用无权重 512 维词元向量（`local:word-cjk2-512-v1`）与 SQLite FTS5；未发送真实微信消息，未读取或输出任何本机凭据、密钥、令牌或个人隐私。
- **受测版本**：经 `git diff --stat d343906..3e4c7cf -- server/ learning/ web/ miniprogram/ contracts/` 核实输出为空，表明三包合入与终审整改未改动应用运行时代码，基于 `d343906` 串行测得的 P1/P2/P3/P6 性能基线与最终受测代码 `3e4c7cf` 的服务端/前端运行时行为完全一致。

## 2. 同一候选干净解压与全量回归结果

在三包合入提交 `bf5187e4eeb5d4d6ea7a9e11de0178069d088e43` 导出的干净隔离解压目录中完成从零前端构建、幂等迁移与端到端复现；在五维独立终审整改提交 `3e4c7cf`（及合入本验收文件后）复跑全量 Python 回归、打包安全校验、脱敏与文档链接门禁，全部退出码 0：

| 项目与受测版本 | 主要命令 | 实测结果 |
| --- | --- | --- |
| 干净解压前端构建与两次幂等迁移（`bf5187e` 干净目录） | `npm run build`（Vite 构建）；两次 `MP_DB=<隔离库> make migrate` | 退出 0。前端静态产物构建通过；首次应用 11 个迁移并过外键检查，第二次输出「数据库结构已是最新。」 |
| Web 与小程序自动化回归（`bf5187e` 干净目录，运行时零改动） | `npm --prefix web test`；`node --test tests/mini/*.test.mjs tests/performance/client/*.test.mjs` | 退出 0。Web Vitest **149 项**通过，原生小程序与计时器 Node **54 项**通过，零跳过 |
| 浏览器全流程 E2E 演练（`bf5187e` 干净目录，运行时零改动） | `MP_REMOTE_ENABLED=0 .venv/bin/python tools/check_browser.py --rehearsal` | 退出 0。单一 Chrome 进程通过 **29 项**（16 夹具 + 4 个人实服 + 1 可控时钟 + 8 教学场景，含报告导出、错题修订与删除排期） |
| 离线空间冒烟与资料检索/OCR 探针（`bf5187e` & `3e4c7cf`） | `tools/smoke_space.py`；`.venv/bin/python -m tests.learning.probe --tesseract`；`tools.rehearsal.generate` | 退出 0。重启保留数据与映射、第 8 页旧引文与第 10 页新检索并存、Tesseract 识别合成扫描页（196.4 ms）、9 账号合成两班演练库生成通过 |
| Python 全量自动化回归（`3e4c7cf` 及补本文件后） | `MP_REMOTE_ENABLED=0 .venv/bin/python -m pytest -q` | 退出 0。**725 项全部通过**（`41393eb` 上非 `HEAD` 打包链路的 710 项全过，`3e4c7cf` 仅移除 `package_delivery.py` 未使用导入；补入本文件后含 `test_package_delivery.py` 15 项共 **725 项**全过，含 M5 新增 33 项运维/质量/打包测试），零跳过 |
| 代码规范、公开文件与文档链接检查（含 `deploy/` 与 `evidence/`） | `ruff check ...`；`python3 tools/check_public.py`；`python3 tools/check.py`；`tools/package_delivery.py --verify` | 退出 0。Ruff 零告警；`check_public.py` 扫描全部交付文本（含 `.service`/`.timer`/`.conf` 等）**0 违规**；`check.py` 与宿主可信打包校验全仓本地链接/锚点、21 用例、10 验收场景与 15 工作包全通过 |

## 3. 串行性能、运维恢复与可用性实测汇总

所有重型计时与恢复演练均在无并行负载、离线（`MP_REMOTE_ENABLED=0`）下串行执行，每项性能测试均先预热 5 次（0 失败）再按规定样本全量计入分母，不以均值或替身代替 P95 与最大值：

| 编号 / 类别 | 负载与边界 | 预热 / 正式样本 | P95 / 最大值 | 上限与失败/超时/降级 | 本机结论与环境限定 | 脱敏证据 |
| --- | --- | --- | --- | --- | --- | --- |
| **P1 常规操作** | 地图、题卡、待复习清单点击至可操作（真 Chrome，回环 HTTP） | 各 5 / 各 30 | 地图 **46.9 / 46.9 ms**；题卡 **29.3 / 29.6 ms**；清单 **45.9 / 46.0 ms** | 各 ≤ 1,500 ms；0 / 0 / 0 | **本机通过**（仅单机回环，非公网 HTTPS） | [p1-measured.json](DEV-013/p1-measured.json) |
| **P2 并发交卷（试点）** | 100 在线（90 闲置）/ 10 人同交 × 10 轮，点击至反馈可见 | 5×10 / 100 | **159.4 / 161.4 ms**（并发重叠 10/10 有效） | ≤ 1,500 ms；0 / 0 / 0 | **本机通过**（单进程 SQLite WAL，非双机拓扑） | [p2-pilot.json](DEV-014/p2-pilot.json) |
| **P2 并发交卷（推广）** | 300 在线（270 闲置）/ 30 人同交 × 10 轮，点击至反馈可见 | 5×30 / 300 | **625.5 / 925.9 ms**（并发重叠 10/10 有效） | ≤ 1,500 ms；0 / 0 / 0 | **本机通过**（单进程 SQLite WAL，非双机拓扑） | [p2-scale.json](DEV-014/p2-scale.json) |
| **P3 资料原件与检索** | 10,000 份 × 50 段 = 500,000 向量（3.02 GB 临时 SQLite，全量实测） | 各 5 / 各 30 | 原件首字节 **2.028 / 2.147 ms**；检索前四段 **959.849 / 966.512 ms** | 原件 ≤ 1,500 ms、检索 ≤ 2,000 ms；0 / 0 / 0 | **本机全量通过**（词元向量 + FTS5；授权/故障控制另测不入分母） | [p3-full.json](DEV-015/p3-full.json) |
| **P4 导师问答（20 问）** | 20 个固定问题首字（≤ 3 s）与全文（≤ 15 s） | — | **未验证**（`--smoke` 离线替身仅自检工具链路，`withinSampleLimits: false`） | 受 DeepSeek **21/21** 额度授权限制 | **未验证（额度受限）**；保留可执行工具 | [DEV-015](DEV-015/verification.md) |
| **P5 教练与地图（各 20 次）** | 教练单步（≤ 20 s）与地图草稿（≤ 30 s） | — | **未验证**（`--smoke` 离线替身仅自检工具链路，`withinSampleLimits: false`） | 受 DeepSeek **21/21** 额度授权限制 | **未验证（额度受限）**；保留可执行工具 | [DEV-015](DEV-015/verification.md) |
| **P6 错题 OCR（20 张）** | 20 张 ≤ 2 MB 合成英文印刷题图（真 Chrome + Tesseract 5.5.2） | 5 / 20 | **214.0 / 214.1 ms**（20/20 标题匹配） | ≤ 5,000 ms；0 / 0 / 0 | **本机样本通过**（手写与真实手机拍照未验证） | [p6-ocr.json](DEV-015/p6-ocr.json) |
| **TLS/HTTPS、恢复、容量与可用性** | 本机 TLSv1.3、迭代一/二备份恢复与 FTS5 重建、表 4-2 容量、3 分钟 60 秒间隔探针 | 迭代一/二各 1 次；探针 3 分钟（19:08–19:10） | TLSv1.3 + `Secure; HttpOnly; SameSite=strict` + 跨源 403；恢复三组指纹全一致且旧版零命中；表 4-2 试点 **17.55 GB** / 三年 **307.32 GB**；探针 3/3 成功（最大 100.44 ms） | 0 失败；4 分钟对照账本（1 漏测 + 1 超时）= 50.0% | **本机演练通过**；探针强制输出 `certifiesAnnualTarget: false`，**不代表年度 99% SLA** | [ops-summary.json](DEV-014/ops-summary.json) |

## 4. 集成复核

五项复核由独立 AI 辅助执行，修订记录见 `41393eb`。需求核对涉及 21 个用例、10 组验收场景和各模块之间的调用。交付核对包括归档边界、文档链接、18 张演示截图与 PDF 的去标识检查。P1、P2、P3 和 P6 的 P95 与最大值由原始样本复算，P4、P5 的离线演练没有计入真实模型计时。

修复涉及打包检查、备份服务读取切换后的 `MP_DB`、探针的环境变量回退和资料归档说明。复核项的处理不能替代教师对教学内容的确认，实际交付条件和限制如下。

## 5. 尚未验证的项目

| 类别 | 未验证项 | 客观边界与后续补验条件 |
| --- | --- | --- |
| 移动真机与硬件 | 真实 iOS / Android 手机端、物理摄像头拍照与真机扫码 | 小程序真平台换证仅在 macOS 微信开发者工具（ARM64 2.02.2612020）完成；小屏 Web 为 Chrome 移动视口；需公网 HTTPS 合法域名与实机复核 |
| 微信模板消息送达 | 真实一次性订阅弹窗、模板推送与手机端通知栏送达 | 测试号无获准模板，未发送真实微信消息；授权/拒收/重发/跨日由 `tests/server/wechat/test_replay.py` 离线重放，待正式主体获准模板后单独留证 |
| 生产 Linux 与公网 HTTPS | Linux 宿主机激活 systemd 单元、Nginx + 公网 CA 证书、微信合法域名 | 本机完成 OpenSSL 自签 TLSv1.3 与安全头实测，Linux 模板尚未在真实 Linux 生产机上线验证 |
| 目标拓扑与年度 SLA | 双机拓扑（应用组/数据检索组各 ≥ 8 核 16 GB）与年度 99% 可用率 | 当前为单写 SQLite WAL 单体且仅完成 3 分钟实时探针观测（`certifiesAnnualTarget: false`），不推演年度 99% 达标 |
| 外部大模型满量计时 | P4（20 问）与 P5（教练/地图各 20 次）DeepSeek 真实计时 | 获授权额度锁为 21/21，M4/M5 零付费调用；获新专项授权后按单账号 ≥ 7 秒间隔使用 `tools/performance/learning` 独立复跑 |
| 实拍与手写 OCR | 真实手机实拍、斜拍、光照不均与手写中文错题图 OCR | P6 20 张实测仅覆盖合成英文印刷体（Tesseract 5.5.2），需实拍样例补验 |
| 教学质量人工签收与成员工时 | 教师确认题集抽检（答案正确数/知识点匹配数/样本量）与组员实际工时 | 教师抽检样本量 = **0**（待真实任课教师签收）；`ProjectEverySprintEstimation.xls` 成员工时栏保持空白，只记录成员实际投入 |
