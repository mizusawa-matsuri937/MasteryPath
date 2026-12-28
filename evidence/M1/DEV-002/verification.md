# DEV-002 · 个人空间服务与持久化

2026-12-28，实施为 part2 开发 Agent。对应 [#2](https://github.com/mizusawa-matsuri937/MasteryPath/issues/2)、UC-01、UC-02、UC-07 与 T-PATH、T-REF。独立分支基线为 `20a496e`，代码受测提交为 `44f81e5`。以下区分服务端独测与三方代码的预联调，阶段结果另见 M1 集成记录。

## 独立复跑

macOS 26.5.1 arm64，uv 0.11.25，Python 3.11.15，SQLite 3.53.1，FastAPI 0.169.1，Starlette 1.11.2，Uvicorn 0.58.0，pytest 9.2.0。使用锁文件及独立临时数据库。

```sh
uv sync --frozen --python 3.11
make migrate
make migrate
make check
.venv/bin/python -m ruff check server tests/server
.venv/bin/python -m pytest -q tests/server
```

均退出 0。空库首次应用 `001_workspace.sql`，第二次无变更。35 项测试通过。初始锁的 httpx 0.29.0 提示 TestClient 适配将弃用，预联调的新锁使用 httpx2 2.18.2 后无该提示。

| 检查 | 观察结果 |
| --- | --- |
| 迁移及事务 | 未提交的表结构和业务数据在注入异常时回滚。启用外键、WAL 及 10 秒锁等待。已应用脚本变化被拒绝。 |
| 会话与归属 | 仅引导请求创建随机会话，服务端只存摘要。跨站请求拒绝。伪造用户头、正文、Cookie 及跨人读写、跨库替换均不能取得对方内容。 |
| 地图和历史 | 空路径为草稿。更名、排序、跨模块移动保持点标识。8 个同修订并发写仅 1 个成功，7 个返回 409。失效库、遗漏已存点、重复标识、停用回调中断均未污染原图。 |
| 原件及版本 | 最新候选与同版重试代次独立核对。替换、下架、重试三种竞争均拒绝旧结果。索引写入中断撤回片段，原生效版本未动。历史引用用测试外键模拟，解关联后仍拒绝删库。 |
| 检索与重试 | 只按授权和生效范围查找，检索期间下架的结果不再返回。拒绝伪造片段和缺失原件，复读真实正文。扫描件模拟首次解析 1 次、补建 3 次，向量故障和写入回滚后仍可补建，未重复 OCR。 |

`tests/server/test_documents.py` 使用测试引擎和 `tests/server/migrations/` 中的最小片段表。停用回调注入模拟取消排期。M2 的签发、判分及排期仅校验交接样例，未将这些替身计入实际业务联调。

## 预联调

在隔离目录按以下版本装配，未修改其他分支。Python 3.12.14，SQLite 3.53.4，其他库按 `5120936` 的锁文件。集成根目录为尚未建库的空目录，不复用正式数据库。

```sh
dest=$(mktemp -d)
git archive 5120936 | tar -x -C "$dest"
git archive 44f81e5 server tests/server fixtures/m2/assessment.json | tar -x -C "$dest"
git archive 05ee31e learning contracts/materials.py | tar -x -C "$dest"
cd "$dest"
uv sync --frozen --python 3.12
.venv/bin/python -m server.migrate
.venv/bin/python -m server.migrate
.venv/bin/python -m pytest -q tests/server tests/integration/test_space.py
.venv/bin/python tools/smoke_space.py
```

各命令退出 0。两份正式迁移均只应用一次，35 项独立测试和 5 项跨包测试通过。实际启动三个 Uvicorn 进程，合成 TXT、Markdown、文本 PDF、真实本地词元向量及 SQLite 索引接通。进程重启后会话、地图、讲义字节仍相同，第二用户无法读原件与引用。向量服务指向不可用回环端口时，原版按关键词命中第 8 页，候选待建，恢复后新版命中第 10 页，历史引用仍定位第 8 页。SQLite 完整性和外键检查通过。

## 复核与交接

- 数据审查 Agent 指出仅零宽字符也能建路径，现已对主题、名称和查询补充分支校验，并增加 3 组不可见字符测试。
- part3 复核发现文件预检会拒绝 UTF-16 BOM。已修正并实际上传大小端各一份合成文件，中文原文及原件字节均一致。双方将索引补建调整为复用原片段和全篇脱敏结论。
- 最初临时拼装只同步 `learning/`，缺少 `Chunk.remote_safe`，3 项集成测试失败。同步同时修订的 `contracts/materials.py` 后复测通过。真实项目使用同一提交树。
- 装配入口为 `server.main:create_app`，测试可注入毫秒时钟、资料引擎及停用回调。默认数据库为 `.local/masterypath.sqlite3`，另设 `MP_DB` 可隔离数据。完整工程构建 Web 后运行 `make start`。首访先取 `GET /api/v1/session`。自定义站点使用 `MP_ALLOWED_HOSTS` 传入逗号分隔的受信主机名。
- [M2 合成样例](../../../fixtures/m2/assessment.json) 提供服务器端来源、题卡、持久化事件、重发及主动重练、19:09 与 19:10 查询边界。M1 的身份依赖原浏览器有效 Cookie，清除该 Cookie 不会把资料自动交给新会话。课程账号绑定、真实教练、云端 OCR、模型质量及性能指标不在本次独立验收内。
