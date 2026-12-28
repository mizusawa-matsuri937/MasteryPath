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

## 账号与教学班

访客可以直接开始私人学习。点“登录 / 注册”创建账号，或使用已有账号登录。浏览器访客空间与账号空间分开。新账号为空且持有原访客会话时，进入账号信息页确认关联。两边都已有记录时保留原空间，不自动覆盖。退出后按原会话的有效期返回访客空间。

| 入口 | 操作 |
| --- | --- |
| `#/account` | 查看当前身份、空间关联状态与退出入口。教师申请在 `#/account/teacher`，通知在 `#/account/notifications`。证明支持 PDF、JPEG 和 PNG，最大 5 MiB。 |
| `#/admin` | 管理员可审核证明、维护账号、确认七项系统参数和查阅审计。按部署说明建立管理员，无默认口令。 |
| `#/courses` | 登录后输入 6 位邀请码或选择二维码图片，也可在允许相机的 HTTPS 或 localhost 页面扫码。图片仅在设备上识别。预览后确认加入，提交时再次核验。 |
| `#/courses/{id}/members` | 任课教师重置邀请码、核对成员、授予或撤销助教。更换邀请码不改变已有成员关系。 |
| `#/courses/{id}/catalog` | 教师和助教维护章、节与知识点。学生从这里开始课内学习。停用点保留历史。 |
| `#/courses/{id}/libraries` | 本班可检索和回查获准的资料，任课教师可上传、替换、下架和处理扫描件。 |
| `#/courses/{id}/bank` | 教师和助教可下载 Excel 模板，预检通过后再确认导入。重名知识点使用本班实际标识。 |
| `#/courses/{id}/assignments` | 任课教师发布和延期，学生作答和回看。所有起止时间按北京时间填写。作业页切题可保留未交草稿，离开、失权或截止后清除。 |

作业题卡转入导师或教练时带原作业与作答标识。已截止的作业只读，来自站内清单的到期复习独立计分。在不同标签页更换账号后，旧页面将清空，须重新载入。会话恢复、资格申请及班级管理的授权由服务端重验。

### 课程回归

在 M3 集成树中使用全新隔离数据库和测试时钟，避免修改正在使用的资料。先运行 `make build` 与 `python3 tools/make_handouts.py`。从仓库根目录启动测试服务。

~~~sh
mkdir -p .local
printf '%s\n' '2026-12-30T19:50:00+08:00' > .local/clock.txt
.venv/bin/python -m tests.server.clocked_app --clock-file .local/clock.txt --database .local/m3-web.sqlite3 --port 18177
~~~

第二个终端从仓库根目录运行 `MP_E2E_URL=http://127.0.0.1:18177 npm --prefix web run test:e2e:teaching`。测试通过管理命令的标准输入创建一次性账号，使用合成 PDF、Excel 和新浏览器上下文，按顺序验证管理员、作业、身份和跨班访问。若自定义隔离目录，设置 `MP_E2E_SERVER` 为完整服务仓库根目录、`MP_E2E_PYTHON` 为对应解释器。将 `MP_E2E_DATABASE` 和 `MP_E2E_CLOCK_FILE` 指向该仓库 `.local/` 内专用文件的绝对路径。运行结束后还原时间文件。

### M4 接口

- 在 `src/routes.ts` 的 `features` 中分别登记报告与错题的顶级路由。每项提供 `page`、`label`、`Icon`、`View`、`requiresAccount`。页面以 `{route}` 接收路径、参数，账号切换时由外壳销毁旧视图。
- 从 `src/courses/CourseList.tsx` 复用 `CourseSelector`。班级数据来自 `GET /courses`，只向选择器传入该操作获准使用的课程，服务端仍需复核每次操作。
- [跨端样例](../fixtures/m4/web.json)展示课堂来源、邀请链接、重复提交、延期反馈和旧消息回查，供后续模块独立接入。
