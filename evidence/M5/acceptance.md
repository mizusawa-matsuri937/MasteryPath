# M5 集成验收 · 质量、性能、部署、恢复与最终交付

2026-12-28，以 M4 主线合并提交 `d3439061f2ae92deb7cc850eb009ff3b6aeb2cc7`（`d343906`，[PR #32](https://github.com/mizusawa-matsuri937/MasteryPath/pull/32)）为基线。M5 三个工作包已合入集成分支 `integration/m5`，经三包轮换复核与五维独立只读终审整改，最终受测代码提交为 `3e4c7cfd1b63bcda65656615afcd2d08ac142cec`（`3e4c7cf`，含 `41393eb` 终审整改与未使用导入清理），随后单提交补充本验收记录文件。按[阶段要求](../../docs/tasks.md#m5)完成本阶段工程集成与交付准备。**本记录严格区分实测结果、离线替身自检与未验证项；所有工程实现、自动化测试与独立审查均由 Agent 协同完成，不代表真实任课教师的教学质量签收或真人成员工时填报。**

| 实施 | 变更与证据 | 非原作者复核 |
| --- | --- | --- |
| part1 · [#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13) | [PR 33](https://github.com/mizusawa-matsuri937/MasteryPath/pull/33) · [DEV-013](DEV-013/verification.md) | part2 交叉复核 + 五维独立只读终审 |
| part2 · [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14) | [PR 34](https://github.com/mizusawa-matsuri937/MasteryPath/pull/34) · [DEV-014](DEV-014/verification.md) | part3 交叉复核 + 五维独立只读终审 |
| part3 · [#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15) | [PR 35](https://github.com/mizusawa-matsuri937/MasteryPath/pull/35) · [DEV-015](DEV-015/verification.md) | part1 交叉复核 + 五维独立只读终审 |

## 1. 受测环境与合规约束

- **本机硬件与运行环境**：Apple M4 Pro（12 核 CPU / 24 GB 内存），macOS 26.5.1 arm64，Python 3.11.15，SQLite 3.53.1，Node v24.22.0，npm 11.19.1，Chrome 159.0.8154.113，Tesseract 5.5.2（系统已装）。
- **费用与安全限制严格遵守**：全程显式离线（`MP_REMOTE_ENABLED=0`），DeepSeek 计数库锁为 **21 / 21**，M4 与 M5 **零次**调用付费 DeepSeek API；未下载或启动任何本地大模型权重，继续使用无权重 512 维词元向量（`local:word-cjk2-512-v1`）与 SQLite FTS5；未发送真实微信消息，未读取或输出任何本机凭据、密钥、令牌或个人隐私。
- **运行时代码一致性核对**：经 `git diff --stat d343906..3e4c7cf -- server/ learning/ web/ miniprogram/ contracts/` 核实输出为空，表明三包合入与终审整改未改动应用运行时代码，基于 `d343906` 串行测得的 P1/P2/P3/P6 性能基线与最终受测代码 `3e4c7cf` 的服务端/前端运行时行为完全一致。

## 2. 同一候选干净解压与全量回归结果

在三包合入提交 `bf5187e4eeb5d4d6ea7a9e11de0178069d088e43` 导出的干净隔离解压目录中完成从零前端构建、幂等迁移与端到端复现；在五维独立终审整改提交 `3e4c7cf`（及合入本验收文件后）复跑全量 Python 回归、打包安全校验、脱敏与文档链接门禁，全部退出码 0：

| 校验类别与受测提交 | 执行命令（逻辑等效） | 实测结果 |
| --- | --- | --- |
| 干净解压前端构建与两次幂等迁移（`bf5187e` 干净目录） | `npm run build`（Vite 构建）；两次 `MP_DB=<隔离库> make migrate` | 退出 0。前端静态产物构建通过；首次应用 11 个迁移并过外键检查，第二次输出「数据库结构已是最新。」 |
| Web 与小程序自动化回归（`bf5187e` 干净目录，运行时零改动） | `npm --prefix web test`；`node --test tests/mini/*.test.mjs tests/tools/*.test.mjs` | 退出 0。Web Vitest **149 项**通过，原生小程序与计时器 Node **54 项**通过，零跳过 |
| 浏览器全流程 E2E 演练（`bf5187e` 干净目录，运行时零改动） | `MP_REMOTE_ENABLED=0 .venv/bin/python tools/check_browser.py --rehearsal` | 退出 0。单一 Chrome 进程通过 **29 项**（16 夹具 + 4 个人实服 + 1 可控时钟 + 8 教学场景，含报告导出、错题修订与删除排期） |
| 离线空间冒烟与资料检索/OCR 探针（`bf5187e` & `3e4c7cf`） | `tools/smoke_space.py`；`.venv/bin/python -m tests.learning.probe --tesseract`；`tools.rehearsal.generate` | 退出 0。重启保留数据与映射、第 8 页旧引文与第 10 页新检索并存、Tesseract 识别合成扫描页（196.4 ms）、9 账号合成两班演练库生成通过 |
| Python 全量自动化回归（`3e4c7cf` 及补本文件后） | `MP_REMOTE_ENABLED=0 .venv/bin/python -m pytest -q` | 退出 0。**725 项全部通过**（`41393eb` 上非 `HEAD` 打包链路的 710 项全过，`3e4c7cf` 仅移除 `package_delivery.py` 未使用导入；补入本文件后含 `test_package_delivery.py` 15 项共 **725 项**全过，含 M5 新增 33 项运维/质量/打包测试），零跳过 |
| 静态质量、公开脱敏与全仓文档链接门禁（含 `deploy/` 与 `evidence/`） | `ruff check ...`；`python3 tools/check_public.py`；`python3 tools/check.py`；`tools/package_delivery.py --verify` | 退出 0。Ruff 零告警；`check_public.py` 扫描全部交付文本（含 `.service`/`.timer`/`.conf` 等）**0 违规**；`check.py` 与宿主可信打包校验全仓本地链接/锚点、21 用例、10 验收场景与 15 工作包全通过 |

## 3. 串行性能、运维恢复与可用性实测汇总

所有重型计时与恢复演练均在无并行负载、显式离线（`MP_REMOTE_ENABLED=0`）下串行执行，每项性能测试均先预热 5 次（0 失败）再按规定样本全量计入分母，不以均值或替身代替 P95 与最大值：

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

## 4. 五维独立只读终审、缺陷修复与复核

在三包合入 `integration/m5` 后，另启 **5 位从未参与 M5 编写的独立只读终审 Agent**，分别从需求架构、安全隐私与一致性、视觉截图去标识与真实用户流程、验证质量与指标诚实度、部署恢复与交付完整性五个维度逐行核查，并同步在 `41393eb` 一次性整改复验：

1. **维度 1 · 需求覆盖与 S1～S7 架构一致性**（0 Blocker / 6 Major / 5 Minor）：核验 21 个 UC、10 组 T 场景、BR-04/08/09/13 与 11 个 SQL 迁移完整覆盖。已在 `docs/architecture-s1-s7.md` 与 `docs/defense.md` 修正 6 处代码事实偏差：① 超期不可提交状态码更正为 `409 SUBMISSION_CLOSED`（区分 `403` 失权）；② F4 同类题 S6 调用名更正为 `bank.available_versions`；③ 明确默认 `LocalEncoder` 不写 `chunk_bands` 且 `chunk_fts` 由 `status='READY'` 级联触发器写入；④ 更正 F2 导师问答在 `delta` 后先 `_save(...)` 落库再发 `citation/card/done`；⑤ 修正判分回滚表清单为 5 张关联写表（消除“八张表”旧口径自相矛盾）；⑥ 修正 `011_mistakes.sql` 复合外键绑定不可变 `source_point_id`/`assignment_point_id`；同步补齐 `policy.py` 返回值、`423 ACCOUNT_LOCKED`、`RATE_LIMITED`、路由清单及 M3 额度表述。
2. **维度 2 · 权限、数据一致性与隐私安全**（0 Blocker / 0 隐私泄露 / 0 假通过 / 4 Major / 5 Minor）：人工逐条复查全部 28 个 M5 变更文件与 6 份 JSON 证据确认零路径/密钥/隐私泄露，核验并发去重、事务回滚与 BR-13 过滤真实有效。已修复全部 Major 与核心 Minor：① `tools/check_public.py` 扩展扫描 `.service`/`.timer`/`.conf`/`.ini`/`.cfg`/`.jsonl` 并覆盖 `PASSWORD`/`TOKEN` 与 `Environment=` 凭据赋值；② `deploy/availability.py` 跳过无 Cookie 前置 `GET /api/v1/session`（消除每分钟 oneshot 累积孤儿 `learners` 行，并在 `tests/deploy/test_m5_ops.py` 新增回归断言）、加 `os.O_NOFOLLOW` 并消除 `--auto-init` 错密二次扣次；③ `deploy/nginx-https.conf.example` 增加 80/443 `default_server` 拒接块、改 `return 301 https://$server_name$request_uri;` 防 Host 头开放重定向、改 `Host $http_host` 并补齐 `/api/v1/` `gzip off;` 与 `http2 on;`；④ `deploy/masterypath-probe.service` 与 `deploy/README.md` 拆出独立无特权用户 `masterypath-probe` 与 `/var/lib/masterypath-probe/`、`InaccessiblePaths=/var/lib/masterypath /var/backups/masterypath /etc/masterypath`，并将 `.env` 权限收紧为 `root:root 0600`；⑤ `tools/package_delivery.py` 增加解压文件数/单文件/总字节上限、大小写不敏感重复文件拦截、禁止输出/报告符号链接跟随与 `0644` 产物权限；⑥ `deploy/capacity.py` 转义列名引号并补充 `teacher_applications`/`sessions`/`account_sessions` 表统计。
3. **维度 3 · 视觉截图去标识与真实用户流程**（0 Blocker / 0 隐私泄露 / 4 Major / 5 Minor）：目视并检查二进制/PDF 元数据核验受控演示包全部 **18 张 PNG**（Web 7 张 + 微信开发者工具 11 张）与 **1 份合成 PDF**，确认零隐私/路径/AppID 泄露。已修复 `docs/defense.md`、`docs/user-manual.md` 与 `tools/rehearsal.py` 的全部 4 项 Major 与 5 项 Minor：① `09-到期前.png` 画面状态栏时间更正为 `18:21`（18:21:51 截图，18:22:24 复查仍为 0）；② 明确多角色同机须用独立浏览器配置文件（Profile），提示同浏览器多个隐身窗口及同主机不同端口共享 Cookie 会触发 `409 SESSION_CHANGED`；③ 明确 `tools/launch.py --demo` 与 `tools/wechat.py serve --demo` 两种互斥 8000 端口启服方式；④ 补充 `python3 tools/make_handouts.py` 讲义准备与现场替换演示顺序；⑤ 修正 `17-hiddenm.png` 移动窄屏标注、`08-detail.png` 折叠态描述、`01-personal.png` 近 30 天与 `study.png` 首页说明、窗口数量与前端导航文案。
4. **维度 4 · 验证质量与指标诚实度**（0 Blocker / 0 Major / 4 Minor）：独立复算全部 P1/P2/P3/P6 原始样本最近秩 P95 与最大值 100% 吻合，确认无均值或替身冒充、无跳过用例、无规格弱化，P4/P5 额度边界与教师样本量 = 0 严格诚实。
5. **维度 5 · 部署恢复与交付完整性**（3 项收尾交付待办 / 4 Major / 6 Minor）：已修复 `deploy/masterypath-backup.service` 加载 `masterypath.env` 避免回退切 `MP_DB` 后脱保并补齐 systemd 沙箱、`deploy/availability.py` 空环境变量回退、`deploy/README.md` 探针属主与可选变量说明、`tools/check.py` 与 `tools/package_delivery.py` 纳入 `deploy/*.md` 与 `evidence/**/*.md` 链接扫描；本验收记录落盘后随即更新 `SprintBacklog.xls`（保持 `ProjectEverySprintEstimation.xls` 成员工时空白）并重新导出最终源代码包交付至本地受控 `MasteryPath_交付/` 目录。

## 5. 诚实未验证项与交付边界清单

| 类别 | 未验证项 | 客观边界与后续补验条件 |
| --- | --- | --- |
| 移动真机与硬件 | 真实 iOS / Android 手机端、物理摄像头拍照与真机扫码 | 小程序真平台换证仅在 macOS 微信开发者工具（ARM64 2.02.2612020）完成；小屏 Web 为 Chrome 移动视口；需公网 HTTPS 合法域名与实机复核 |
| 微信模板消息送达 | 真实一次性订阅弹窗、模板推送与手机端通知栏送达 | 测试号无获准模板，未发送真实微信消息；授权/拒收/重发/跨日由 `tests/server/wechat/test_replay.py` 离线重放，待正式主体获准模板后单独留证 |
| 生产 Linux 与公网 HTTPS | Linux 宿主机激活 systemd 单元、Nginx + 公网 CA 证书、微信合法域名 | 本机完成 OpenSSL 自签 TLSv1.3 与安全头实测，Linux 模板尚未在真实 Linux 生产机上线验证 |
| 目标拓扑与年度 SLA | 双机拓扑（应用组/数据检索组各 ≥ 8 核 16 GB）与年度 99% 可用率 | 当前为单写 SQLite WAL 单体且仅完成 3 分钟实时探针观测（`certifiesAnnualTarget: false`），不推演年度 99% 达标 |
| 外部大模型满量计时 | P4（20 问）与 P5（教练/地图各 20 次）DeepSeek 真实计时 | 获授权额度锁为 21/21，M4/M5 零付费调用；获新专项授权后按单账号 ≥ 7 秒间隔使用 `tools/performance/learning` 独立复跑 |
| 实拍与手写 OCR | 真实手机实拍、斜拍、光照不均与手写中文错题图 OCR | P6 20 张实测仅覆盖合成英文印刷体（Tesseract 5.5.2），需实拍样例补验 |
| 教学质量人工签收与成员工时 | 教师确认题集抽检（答案正确数/知识点匹配数/样本量）与组员实际工时 | 教师抽检样本量 = **0**（待真实任课教师签收）；`ProjectEverySprintEstimation.xls` 成员工时栏保持空白，严禁以 Agent 耗时充数 |
