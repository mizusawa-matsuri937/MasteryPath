# M1 · 个人学习空间与资料基础

2026-12-28 验收通过，交给 M2。受测候选 [b0a09e9](https://github.com/mizusawa-matsuri937/MasteryPath/commit/b0a09e975d082b2c300f77fc223c696b5985c43b) 已含三项工作包及复核修复。集成 [PR #16](https://github.com/mizusawa-matsuri937/MasteryPath/pull/16)。下列复核由 AI Agent 执行，未将其计为组员的人工验收。

| 工作包 | 代码与证据 | 独立检查 |
| --- | --- | --- |
| part1 [#19](https://github.com/mizusawa-matsuri937/MasteryPath/pull/19) | [DEV-001](DEV-001/verification.md)，含全图专项实现及 6 张实测截图 | part2 轮换复核，独立体验审查与主 Agent 各自在真实 Chrome 操作 |
| part2 [#17](https://github.com/mizusawa-matsuri937/MasteryPath/pull/17) | [DEV-002](DEV-002/verification.md)，提供迁移、会话和持久化 | part3 轮换复核，独立数据审查，part2 组织服务接线 |
| part3 [#18](https://github.com/mizusawa-matsuri937/MasteryPath/pull/18) | [DEV-003](DEV-003/verification.md)，提供解析、索引和模型端口 | part1 轮换复核，独立检查分块脱敏、重试和版本读取 |

## 同一候选复现

集成负责人和非作者架构审查 Agent 分别用空目录解包。macOS 26.5.1 arm64，Python 3.12.14、SQLite 3.53.4、uv 0.11.25、Node 24.22.0、npm 11.19.1、Chrome 159。另有 [Ubuntu 24.04 CI](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52252464925) 完成构建、两次迁移、自动化测试、重启和真实浏览器联调。以下命令均退出 0。

~~~sh
dest=$(mktemp -d)
git archive b0a09e9 | tar -xf - -C "$dest"
cd "$dest"
python3 tools/check_public.py --archive .
UV_PYTHON=3.12 make setup
make build
make migrate
make migrate
python3 tools/make_handouts.py
make test
.venv/bin/python tools/smoke_space.py
npm --prefix web run test:e2e
~~~

另开终端在解包目录运行 `MP_DB=.local/browser.sqlite3 .venv/bin/python -m uvicorn server.main:app --port 19181`，用 `MP_E2E_URL=http://127.0.0.1:19181 npm --prefix web run test:e2e:live` 测试。退出后停止测试服务。若已按[本机模型说明](../../tools/local_models/README.md)启动 Qwen 和 BGE 并有 Tesseract 语言包，可独立重跑 `.venv/bin/python -m tests.learning.probe --bge --qwen --tesseract` 和 `.venv/bin/python tools/smoke_space.py --bge`。

| 验收范围 | 在候选上的实测 |
| --- | --- |
| 空环境与构建 | 128 个交付文件扫描无命中，160 处本地引用通过。001、002 迁移各执行一次，第二次无变更。131 项 Python、17 项 Web 单元及组件测试通过，另有 6 项合成响应和 2 项真实服务 Chrome 流程通过。 |
| T-PATH | 无账号、无模型建空路径，手工编排模块和点、取消与再次编辑、跨进程读回。双标签冲突保留输入，10 线程提交同一修订时 1 成功、9 冲突。目录与全图联动，键盘可选点。 |
| T-REF | TXT、Markdown、PDF 原件与位置正确。真实扫描页先提示确认，Tesseract 识别成功。旧候选晚到不能覆盖当前版，故障待建不替换旧版。下架排除新检索，原件失效拒绝片段，跨用户拒绝读取。 |
| 重启与故障 | 本地词元向量、真实 BGE 各执行一次三进程演练，均通过。将向量地址指向未监听的回环端口，关键词只命中原范围。恢复后补建，当前版第 10 页，历史版第 8 页，外键和完整性正常。 |
| 独立复核 | 另有 44 次真实 HTTP 状态与内容核对、中文原件两种格式三种编码回查通过。纯键盘、375 和 390 像素窄屏、长名称、断网重试及 30 个点的全图由独立体验审查复验。小屏为浏览器视口。 |

本机推理探针使用合成输入、llama.cpp b13743、Qwen3-4B-Instruct-2507 Q4_K_M 和 BGE-small-zh-v1.5 F16。三次 scheduler 查询依次命中第 8、10、10 页，三次无关查询均空。Qwen 数值 JSON 正确，单次 SSE 首字 65.9 ms、30 个字符完整接收 299.9 ms。单张合成扫描页 Tesseract 167.1 ms。此处未进行 P1～P6 或教师样本质量验收。没有向付费服务发送资料。

## 修复与交接

修正了首次建库未选中、失败提示颜色、移动焦点、跨标签直达、UTF-16 原件编码、分块截断身份标签、重复识别及超长段。首次解包检查依赖 Git 索引，已支持源码压缩包。候选 17dd744 的同名测试收集冲突在 macOS 和 CI 均出现。将集成测试放入独立包后，在 b0a09e9 以完整原命令复测通过。独立架构验收同意放行。详细故障与替身范围见各包记录。

- DEV-004 取得 [Web 事件与到期清单](../../fixtures/m2/web.json)及路径、资料页面。
- DEV-005 取得 [签发、作答、来源和时钟](../../fixtures/m2/assessment.json)及 `server.main.create_app` 的数据库、时钟和同事务停用回调。
- DEV-006 取得 [导师、地图及教练样例](../../fixtures/m2/learning.json)、[模型接口](../../learning/providers/README.md)与 [0.3 契约](../../contracts/m2.md)。在同一候选运行 `.venv/bin/python -m pytest tests/integration/test_handoff.py` 可交叉核验共享字段。

后续须验证真实持久问答和作答事务。M1 的历史定位以资料版本和检索片段为输入。云端 OCR、DeepSeek、Safari、Edge、微信平台与移动真机均未在本阶段作实测承诺。
