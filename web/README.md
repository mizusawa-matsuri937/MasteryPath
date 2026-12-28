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
