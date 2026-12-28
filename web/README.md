# MasteryPath Web

浏览器通过同源 `/api/v1` 访问业务服务。React 负责表单和视图状态，服务器负责保存与授权。正式包不加载合成样例。

## 开发与运行

使用 Node 22.12+ 或 24 和 npm。首次安装在仓库根目录执行 `make setup`。运行 `make build` 后用 `make start` 启动，访问 [本机学习空间](http://127.0.0.1:8000/)。后端在启动时查找 `web/dist`，先构建再启动。开发调试可用两个终端分别运行 `make dev` 与 `make web`。

Vite 默认将 `/api` 代理到 `http://127.0.0.1:8000`，保留原 Host 以便校验 Origin。后端端口变更时，在启动 Vite 的终端使用 `MP_API_TARGET=http://127.0.0.1:8001 make web`。只将代理指向受信任的本机实例。浏览器不传身份字段，先取得会话，再加载路径和资料库。未绑定账号的空间依赖当前浏览器的 Cookie。

| 入口 | 使用方式 |
| --- | --- |
| `#/` | 首次可只填主题，后续从“新建路径”增加其他主题。用 ⌘ K 或 Ctrl K 查找路径和资料库。 |
| `#/paths/{id}` | 点击添加模块，在名称输入框按 Enter 新增知识点。上下移按钮能调整顺序。停用需确认，取消编辑不写入。发生并发冲突时点“重新读取”，对照后自行决定是否放弃当前草稿。 |
| 地图的“全图” | 方向键选点，Home、End 到首末可学点。缩放后可拖动空白区域，或点击“定位当前点”。目录与全图共用选点状态。 |
| `#/libraries/{id}` | 选择文件或拖放上传。仅通过“替换”更新同一资料，同名文件可并存。进入“版本记录”按关键字、页码或段落回查。 |
| 关联检索 | 从路径点“关联资料库”保存勾选项。选择知识点后，可改关键词检索。点命中项时重新验权定位原文。 |

## 验证

从仓库根目录运行。开发测试使用独立实例、合成样本与新的浏览器上下文。真实联调会在该实例中写入测试数据。

~~~sh
npm --prefix web test
npm --prefix web run build
npm --prefix web run test:e2e
python3 tools/make_handouts.py
MP_E2E_URL=http://127.0.0.1:8000 npm --prefix web run test:e2e:live
~~~

- `tests/` 使用 Vitest 与 jsdom，检查契约、组件、状态转换和交接样例。
- `e2e/fixtures/` 以 Playwright 路由替身重现失败、网络中断和权限变化。测试自动启动本机 Vite，默认端口 15171，可设置 `MP_E2E_PORT`。
- `e2e/live/` 对运行中的隔离实例实传资料，全程不拦截接口。两类 E2E 默认用本机 Chrome，可设置 `MP_CHROME_PATH` 指定可执行文件。设置 `MP_E2E_SCREENSHOTS` 会在指定目录保存联调截图，相对路径以 web 为基准。

前端通用入口在 `src/App.tsx`。API 与错误类型在 `src/api.ts`，组件、请求状态和原生弹窗在 `src/components/`，知识地图编辑与全图在 `src/paths/`，资料及原文定位在 `src/library/`。向上游提交编辑时使用 `src/paths/draft.ts` 中的字段白名单。

## 学习与复习

在地图选择当前知识点。从“向导师提问”“学习教练”“题卡练习”进入，同一知识点可切换三种方式。重新生成地图先核对差异，取消不会改变内容。停用的知识点在地图目录中仍有“查看历史”，可回看问答、引用原文、教练和作答记录。

| 入口 | 交互 |
| --- | --- |
| `#/learn/{scopeId}/{pointId}/tutor` | Enter 发送，Shift + Enter 换行，点编号查看版本和片段。中断可重发，权限失效后清空相应回答和原文。 |
| `#/learn/{scopeId}/{pointId}/coach` | 开始后按“下一步”推进，等待作答时先提交原题。刷新后会恢复待答状态或展示结束原因。 |
| `#/learn/{scopeId}/{pointId}/practice` | 选题型生成新题。未配置模型时，通过“自建自测卡”创建私人简答题。提交后反馈丢失先取回结果，主动重练才另开作答。 |
| `#/reviews` | 清单、导航数字和改期依据服务端时间，按北京时间显示。未到期的排期可从地图改期。 |
| `#/flags` | 从回答、生成题进入报错。已停推的本人生成题可修订、提交独立复核。通过后从旧记录打开修订版。 |

学习组件在 `src/study/`。公式通过 KaTeX 本地渲染，未闭合或不支持的表达式保留原样。流式事件与历史读取均按当前范围和知识点隔离。后端契约及合成输入见 [M2 接口](../contracts/m2.md)和 [M3 显示样例](../fixtures/m3/web.json)。

### 检查到期边界

请在集成 M2 服务端、已构建 Web 的隔离环境执行。先在仓库根目录开一个终端，创建独立测试库和时间文件。测试时钟仅存在于测试入口。

~~~sh
mkdir -p .local
printf '%s\n' '2026-12-30T19:00:00+08:00' > .local/e2e-clock.txt
.venv/bin/python -m tests.server.clocked_app --clock-file .local/e2e-clock.txt --database .local/e2e-clock.sqlite3 --port 15185
~~~

在另一个终端的仓库根目录执行下列命令。浏览器测试会修改上述专用时间文件，结束后还原。若使用不同路径，设置 `MP_E2E_CLOCK_FILE` 为 `.local/` 下专用文本文件的绝对路径。

~~~sh
python3 tools/make_handouts.py
MP_E2E_URL=http://127.0.0.1:15185 npm --prefix web run test:e2e:live
MP_E2E_URL=http://127.0.0.1:15185 npm --prefix web run test:e2e:clock
~~~

### 检查实际模型

在隔离实例的服务端配置本机模型、向量服务与独立数据库，启用后再启动服务。在仓库根目录执行 `MP_E2E_URL=http://127.0.0.1:8000 npm --prefix web run test:e2e:models`。这项验证会真正请求模型，使用合成讲义、地图和题卡。输出会随模型变化。没有可用模型时可独立执行前述样例、真实业务和时间边界验证。
