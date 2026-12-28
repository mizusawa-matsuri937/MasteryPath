# DEV-001 · 个人学习空间与知识地图

2026-12-28。对应 [#1](https://github.com/mizusawa-matsuri937/MasteryPath/issues/1)，覆盖 UC-01、UC-02 的手动分支、UC-07 及 T-PATH、T-REF 的 M1 环节。实施为 part1 开发 Agent，全图子组件由独立开发 Agent 提交并合入。part2 与独立体验 Agent 参与复核。此处为工作包记录，同一候选合并后的整体验收另记。

## 实测基线

前端 `d569b14`，服务端 `84b89ef` 的 server 目录，资料处理 `0ccdc5c` 的 learning、contracts 目录。分别从开发分支导出至独立测试目录。macOS 26.5.1 arm64、Node 24.22.0、npm 11.19.1、Vite 7.3.8、Playwright 1.66.1、Chrome 159.0.8154.113，浏览器桌面视口 1280 × 800。真实服务使用 Python 3.11、SQLite 独立数据库、本地词元向量和合成资料。

| 实测命令 | 退出码与结果 |
| --- | --- |
| `python3 tools/check.py` | 0，仓库检查及本地引用通过 |
| `cd web && npm ci --cache .cache/npm --offline --no-audit --no-fund` | 0，首次联网安装后用锁文件及本地缓存重装 166 个包。首次安装用普通 npm ci |
| `npm --prefix web run build` | 0，TypeScript 检查和生产构建通过 |
| `npm --prefix web test` | 0，5 个文件 17 项通过，包含 2 个交接样例一致性测试 |
| `npm --prefix web run test:e2e` | 0，6 项 Chrome 测试通过，网络用样例替代 |
| `python3 tools/make_handouts.py` | 0，生成三份合成 PDF |
| `MP_E2E_URL=http://127.0.0.1:18171 MP_E2E_SCREENSHOTS=../evidence/M1/DEV-001/screens npm --prefix web run test:e2e:live` | 0，2 项真实前后端 Chrome 流程通过，无接口替身 |

复跑真实流程前，在集成仓库中执行 `make setup && make build`，再开独立终端执行 `MP_DB=.local/m1-web-test.sqlite3 .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 18171`。选择未占用的端口及独立测试数据库。浏览器启动和环境变量见 [Web 使用说明](../../../web/README.md)。

## 结果与修正

- [初次建路径](screens/01-start.png) → [目录](screens/02-map.png) → [全图](screens/02-overview.png)。无账号、无模型、无资料先建路径，添加模块、知识点、选择类型，刷新后读回。取消修改保留原图。全图用 End 到末点，右侧详情联动，缩放至 115% 后切回目录仍选中原点。
- [资料库](screens/03-library.png) → [历史原文](screens/04-history.png)。上传真实 Markdown、TXT、文本 PDF。对同一资料替换一次后，新版命中第 10 页，旧版仍能在第 8 页找到原段落。输入文件放在 v1 与 v3 样本目录，实例分配的版本号为 1、2。独立会话访问同一原件返回 403，响应不含正文。受关联库不能删除，下架后两版可回看，解除关联后刷新生效。
- [双标签冲突](screens/05-conflict.png)。后一标签保存冲突时保留未提交输入，可查看另一标签已保存的修订，明确选择后才载入。审查发现旧标签未见其他标签新建的资源，修复为首次直达未知标识时重读当前会话目录，已用三个真实标签验证。
- 首次从路径新建资料库，原实现未自动勾选新库。现已把新库标识带回待确认关联表单，并由组件和真实浏览器断言。失败提示改用警告样式，切路由清除旧提示，移动抽屉使背景不可交互，Esc 关闭后归还焦点。独立体验复测覆盖 375 宽布局、拖动、定位、长图、停用点跳过。
- 路由样例另测空白主题、拒绝访问、断网时保留输入、键盘建图与冲突、上传失败重试、待建索引、OCR 明确同意和引用失权。新增历史搜索检查时，Chrome 首次 Esc 清空非空搜索框，旧脚本因对话框仍打开而超时。现分别断言首次清空、再次退出，重装后整套通过。
- 早期独立联调只取了资料处理代码，漏取同步变更的 Chunk 契约，文件上传失败。改为按同一版本导出 learning 与 contracts，三种资料实传复跑通过。

## 独立复核

part2 开发 Agent 独立复测 `d569b14` 与服务端集成版 `a380dde`，重装、构建、17 项单测、6 项样例与 2 项真实浏览器流程均通过。另用 9 模块、24 个点（含空模块和停用点）验证 1280、1024、801、390 像素宽度的页面无横向溢出，方向键跳过停用点，150% 缩放后侧栏仍联动。实际点开原件，Chrome 内置 PDF 阅读器显示第 8 页。复核意见为工作包可放行，独立脚本和临时验收数据未上传。

## 交接与范围

[0.3 展示样例](../../../fixtures/m2/web.json) 提供带引用、无命中、检索故障、中断重发、等待作答与到期清单输入。独立复跑用 `npm --prefix web test -- tests/handoff.test.ts`。M2 复用地图草稿、状态组件和同源 API。模型问答、教练决策、计分、实际排期撤销、课程权限等须在后续相应阶段验收。此次工作包未做云端 OCR、Edge、Safari、移动真机或正式负载测量。
