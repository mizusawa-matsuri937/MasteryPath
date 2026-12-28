# DEV-004 学习端验证

2026-12-28 · [Issue #4](https://github.com/mizusawa-matsuri937/MasteryPath/issues/4) · part1 实施，题卡专项 Agent 协作，part2 与独立需求、体验 Agent 复核。覆盖 UC-02～05、UC-08、UC-10，T-PATH、T-REF、T-REV、T-COACH。

## 受测版本和结果

Web 从 M1 的 `b54dbcb` 开始，代码及测试版本 `8be7e53`。macOS 26.5.1 arm64，Node 24.22.0，npm 11.19.1，Python 3.11.15，Vitest 4.1.12，Playwright 1.66.1 和本机 Chrome 159。浏览器使用中文、北京时间、1280 × 800 和隔离上下文，只有合成数据。下表命令从仓库根目录执行，测试服务配置见 [Web 复现说明](../../../web/README.md)。

| 命令 | 检查结果 | 受测组合 |
| --- | --- | --- |
| `npm --prefix web test` | 50/50，连续运行五轮，均退出 0 | Web 单测、组件、契约与交接样例 |
| `npm --prefix web run build` | 类型检查、构建退出 0 | 正式包 |
| `MP_E2E_PORT=15174 npm --prefix web run test:e2e` | 13/13，退出 0 | Chrome + Vite，网络层重放 M1/M2 合成响应 |
| `MP_E2E_URL=http://127.0.0.1:18174 npm --prefix web run test:e2e:live` | 4/4，退出 0 | Web 正式包 + DEV-005 `7411094` + DEV-006 `9d79e37`，本机 FastAPI、SQLite，不配置生成模型 |
| `MP_E2E_URL=http://127.0.0.1:18174 MP_E2E_CLOCK_FILE=../.local/clocked/clock.txt npm --prefix web run test:e2e:clock` | 1/1，退出 0 | 同一真实业务服务，仅改变服务端测试时钟 |
| `MP_E2E_URL=http://127.0.0.1:19204 npm --prefix web run test:e2e:models` | 2/2，17.9 秒，退出 0 | 较早的 Web `50e2306` + DEV-005 `5eb2571` + DEV-006 `2521ea5`，独立库，本机 Qwen3-4B-Instruct-2507 Q4_K_M 与 BGE-small-zh-v1.5 F16 |

联调在临时目录装配同一 Web 构建产物、相应提交的 `server`、`tests/server` 与 `learning`。测试时钟文件初始值为 `2026-12-30T19:00:00+08:00`。先运行 `python3 tools/make_handouts.py` 生成讲义。设置 `MP_E2E_SCREENSHOTS=.cache/m2` 可在 `web/.cache/m2` 重建截图。真实模型组未使用线上服务，单次流程通过不代表全量模型质量或性能达标。候选提交的统一联调另见里程碑记录。

## 业务证据

- T-PATH 从空白路径创建模块，关联资料并上传。对照[模型草稿差异](screens/map-diff.png)，允许改名、取消与保存，停用旧点需二次确认。停用最后一点回到草稿。只读的[原文入口](screens/archived-reference.png)、教练和[作答记录](screens/archived-practice.png)可继续访问。浏览器测试断言三个历史页没有非 GET 请求。恢复该点后保留 20% 掌握度，旧排期不会复活。
- T-REF 真实模型[根据本人资料回答](screens/tutor.png)。用 TXT 替换 Markdown 后重新进入，仍能查看[引用当时的版本](screens/citation-historical.png)。网络重放另测错误页号、流中失权、请求迟到、断流重发、无命中、检索故障。未核验独立引用号被过滤，公式、代码、数组和网址保留原文。KaTeX 不信任 HTML 和外部资源。
- T-COACH 真实模型完成教练首步，刷新读取原运行和中止状态。用 M1 录制样例重放[第 12 步原题答错](screens/fixture-coach-12.png)，确认连错三次停止且不请求第 13 步。独立重练和复核后新版通过新作答标识提交，组件测试核对没有推进旧运行。生成题报错后停推，修订并经模型复核，从旧记录进入[新版练习](screens/corrected.png)，两版保留。
- T-REV 四次答对、一次答错后为 70%。[19:00 再次答错](screens/wrong-1900.png)降至 60%，19:09 无任务，刷新到 [19:10 恰有一项](screens/reviews-1910.png)。答对达到 80%，次日 19:10 再练正确，排期到 2027-01-06 19:10。跨日显示逾期，拒绝过去时间，改至 1 月 7 日 15:30 后在新时间出现。开放题标为未判分，不展示本次进度变更。

## 修复和复核

1. 体验复核在桌面发现移动选点框重复、发送区超出视口。修复样式优先级后，发送按钮完整可见。降级提示移至摘录前，旧反馈标注“本轮保存时”。独立体验 Agent 复跑 25 个状态。
2. 首轮真实业务复核确认反馈丢失可读回，旧卡却无法进入复核后的新版。新增入口后，part2 在真实后端核对反馈丢失、冲突、重练、历史和新版签发。另复现等待下一轮时已打开的上一轮原文在失权后仍可见，修复后双方浏览器用例均通过。
3. 需求复核发现停用点缺少历史入口。补齐三个只读标签后，part2 在 `b9a3559` 独立复跑四项真实服务检查。随后补测区分普通中括号与出处、教练重练和复核版本。快速输入时下一帧焦点重置偶尔截断 FCFS，改成题卡挂载时同步定位，保留原断言并连续验证五轮。part2 在 `8be7e53` 独立复跑 50 项 Vitest、五轮题卡测试、13 项 Chrome 样例，又仅替换教练出题决策，实际签发、首答、停止、重练、逐键输入 FCFS、提交和刷新连续三次均未改变旧教练运行。

## 交接

[课程呈现样例](../../../fixtures/m3/web.json)包含同人跨班角色、待审教师、助教、管理员、作业延期、只读、拒绝访问和同名私人点。M3 需以服务端实际授权结果更新界面。当前样例只检验显示约定。交互与真实服务的复现命令见 [Web 说明](../../../web/README.md)。
