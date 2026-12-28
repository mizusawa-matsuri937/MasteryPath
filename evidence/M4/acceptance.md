# M4 集成验收 · 微信学习、错题与学情

2026-12-28，以 M3 主线 `0073e45` 为基线，最终受测版本 `a944b1abe0cb7cbfe54a06709cd43674b334d611`。三个工作包已集成，[Ubuntu CI](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52274636755) 通过。按[阶段要求](../../docs/tasks.md#m4)允许交接。开发者工具的真实登录已核验，手机硬件和实际订阅投递仍未验收。工程与自动化结论由 Agent 开发、轮换和独立复核，不代表真实教学质量或教师签收。

| 实施 | 变更与证据 | 非原作者复核 |
| --- | --- | --- |
| part1 · [#10](https://github.com/mizusawa-matsuri937/MasteryPath/issues/10) | [PR 31](https://github.com/mizusawa-matsuri937/MasteryPath/pull/31) · [DEV-010](DEV-010/verification.md) | part2、架构与跨端专项 |
| part2 · [#11](https://github.com/mizusawa-matsuri937/MasteryPath/issues/11) | [PR 29](https://github.com/mizusawa-matsuri937/MasteryPath/pull/29) · [DEV-011](DEV-011/verification.md) | part3、数据与体验专项 |
| part3 · [#12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12) | [PR 30](https://github.com/mizusawa-matsuri937/MasteryPath/pull/30) · [DEV-012](DEV-012/verification.md) | part1、数据与体验专项 |

## 同一提交联调

macOS 26.5.1 arm64，Python 3.12.14、SQLite 3.53.4、Node 24.22.0、npm 11.19.1、Chrome 159。导出提交到隔离目录，Python 按锁文件同步，前端沿用前一候选已安装且清单、锁文件一致的 npm 依赖。CI 独立安装。完整仓库按根目录说明先执行 `make setup`。

| 操作 | 实测 |
| --- | --- |
| `make build`、两次 `make migrate`、`make test` | 退出 0。Python 692 项，Web 149 项，原生小程序与计时器 Node 54 项通过。11 个迁移，未跳过失败用例。 |
| `.venv/bin/python tools/smoke_space.py`、`.venv/bin/python -m tests.learning.probe --tesseract` | 退出 0。重启保留资料与映射，关键词回退在原范围内，第 8 页旧引文与第 10 页新检索并存。系统 Tesseract 识别合成扫描页。 |
| `.venv/bin/python tools/smoke_upgrade.py --repository <完整仓库>`、`.venv/bin/python -m tools.rehearsal` | 退出 0。真实 M2 旧库升级、显式认领、重启、原答重发通过。演练生成两班和全套角色、教师题、错题修订及第 2 轮练习。 |
| `.venv/bin/python tools/check_browser.py --rehearsal --screenshots` | 退出 0。单一 Chrome 测试进程，16 个夹具场景、4 个个人实服、1 个可控时钟、8 个教学场景均通过，共 29 项。另行执行本地课堂四角色 87 次业务请求。检查实际报告导出、错题录入更正和删除后排期。 |
| [跨端异常用例](../../tests/integration/test_m4_resilience.py) | 已计在上述 Python 回归内。受控微信失败不改清单，授权重发不增加次数。建议不可用仍有统计，OCR 超时后原图可读并能校正。两端共用同一答案，19:09:59.999 无任务，19:10 只有一项。 |

## 真平台样本与边界

- 主集成在签名的微信开发者工具 ARM64 2.02.2612020 导入 12 页项目，使用受控测试号、独立数据库及合成班级。实际换证组合为 `dbfd030` 小程序、`7dc2c24` 微信服务、`52f3c65` 装配、`d165819` 错题加来源修复 `96ddce3`。真实 `wx.login`、服务端 `code2Session`、首次确认、入班、查看延期作业、答错和录入错题成功。初次确认经自动化的表单提交事件完成。原题受限时反馈不含完整解析，同类题取得教师题。
- 实际北京时间 18:12:25 保存，库内计划 18:22:25。开发者工具刷新于 18:21:51 和 18:22:24 均显示 0，18:22:34 显示 1 个到期点及红点。测试项目及服务已关闭。此为联调过程中的平台样本。最终候选通过原生代码、HTTP 与数据库回归，未重复外部换证。
- 设备照片仅用合成文件和拒权替身；开发机 Web 实测合成图片点击到可编辑约 231 ms，单样本不代表 P6。未验证真实 iOS、Android、物理摄像头或线上域名。无可用模板，未发送微信消息。授权、拒收、重复回执和投递故障采用[离线重放](../../tests/server/wechat/test_replay.py)。未付费调用模型，未把替身输出计入服务质量。
- 原始平台工程副本、账号及过程截图只留本机受控目录，不公开身份、密钥、邀请码、真实题图和日志。

## 缺陷、修复与复核

1. 开发者工具的同站请求初次被拒。按配置的应用编号、官方来源和标记核对，保留普通浏览器同源限制。修正扫码另一端失效导致本端被退出、绑定缺二次确认和切号误传旧图。微信会话遗漏写入时整笔回滚。独立架构审查用三端并发、失权及静默写入反例复验。
2. 错题改分类后，原签发点的受限反馈曾提前可见。现重验作业、历史点和当前点。错题轮次与判分同事务，末步失败时核对八张表未变。手动分类按钮曾触发误保存，经修复后鼠标、键盘分类与取消均为零次写入，明确确认只写一次。
3. 班级报告先验任课权限再取数。四人隐藏、五人含零分均值 0.16、多人重复提问按人计。修复重叠子组可通过差额反推、建议文字虚报数量。独立数据审查在 `640b3cf` 复核七组专项。独立体验审查验证六人班、四人班及窄屏错题轮次。
4. `640b3cf` 内的微信测试先挂载静态首页再补路由，导致 40 项 HTTP 405。最终在正式装配层统一注册，增加静态首页回归。57 个相关测试及上述完整候选均通过。专项与全量数据不累加。

## M5 接手位置

使用合入后的主线与[演练入口](../../README.md)，浏览器与小程序共用课堂。交接 [P1、P2](../../tools/performance/client/README.md)、[P3](../../tools/performance/search/README.md)、[P4～P6](../../tools/performance/learning/README.md)、[备份与两次迭代恢复](../../deploy/backup.md)及[错题样例](../../fixtures/m5/mistake-replay.json)。P3 当前仅 30 份、1,500 段[实测](DEV-012/p3-sample.json)，全规模需约 7 GiB 临时余量。M5 另核实正式设备、网络、可用性、教师确认与授权。默认保持离线，真实服务需独立的可用授权。
