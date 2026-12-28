# MasteryPath S1～S7 子系统调用、接口、事务与表约束说明

本文对应《软件需求规约》V3.3 与 [M5 补充验收要求](tasks.md#集成与复核的实际做法)，基于当前同源模块化单体代码库，系统梳理 S1～S7 七大子系统的代码映射、跨子系统调用流、提供方接口契约、关键写事务边界以及全部 11 个 SQLite 迁移（`001`～`011`）的主键、外键、唯一约束、触发器与防重隔离机制。全局分工参见[模块职责与联调约定](design.md)。

## 1. 系统装配与 S1～S7 代码目录映射

应用由 [server/main.py](../server/main.py) 的 `create_app()` 统一装配：单进程 FastAPI 提供 `/api/v1` 接口与同源静态 Web 产物，持久化采用单写实例 SQLite WAL（[server/db.py](../server/db.py)），按编号顺序自动应用 `server/migrations/` 与 `learning/migrations/` 中的 11 个迁移脚本。

| 子系统 | 业务职责（V3.3 用例） | 服务端核心代码模块 | 前端与小程序入口 | 对应 SQL 迁移 |
| --- | --- | --- | --- | --- |
| **S1 路径与地图** | 学习路径创建、知识地图草稿与修订、课程章/节/点目录维护（UC-01、UC-02、UC-13C 目录） | `server/workspace.py`、`learning/tutor/maps.py`、`learning/course/catalog.py`、`learning/course/catalog_outline.py` | `web/src/paths/`、`web/src/classroom/` | `001`、`008` |
| **S2 导师与题卡** | 默认选点、流式资料问答、引文落库、内容报错复核、统一题卡签发与判分（UC-03、UC-04、BR-04） | `learning/tutor/`（`dialogue.py`、`cards.py`、`records.py`、`reports.py`、`markers.py`）、`server/assessment/`（`routes.py`、`cards.py`、`submission.py`、`reading.py`、`access.py`） | `web/src/study/`、`miniprogram/pages/{chat,attempt,study}/` | `003`、`004` |
| **S3 AI 教练** | 单点唯一活跃运行、12 步状态机、已保存作答观察与补同步（UC-05 含 UC-06） | `learning/coach/`（`routes.py`、`state.py`、`decision.py`、`views.py`）、`learning/providers/chat.py` | `web/src/study/` | `005`（及 `003` `coach_outbox`、`004` `learning_requests`） |
| **S4 资料库与引用** | 私有库与课程库管理、原件落库、解析切分、版本切换、授权检索、关键词回退与引文回查（UC-07、UC-08、BR-08） | `server/libraries.py`、`server/documents.py`、`server/versions.py`、`server/retrieval.py`、`contracts/materials.py`、`learning/library/`（`extraction.py`、`index.py`、`retrieval.py`）、`learning/providers/`（`embedding.py`、`ocr.py`） | `web/src/library/` | `001`、`002`（及 `006` `course_libraries`） |
| **S5 复习与学情** | 个人掌握度与间隔重排、实时到期清单、手工改期、个人报告与 PDF 导出、班级小样本保护汇总（UC-10、UC-11A、UC-11B、BR-09） | `server/review/`（`schedule.py`、`routes.py`）、`server/reports/`（`routes.py`、`windows.py`、`statistics.py`、`disclosure.py`、`advice.py`、`pdf.py`）、`server/wechat/dispatch.py` | `web/src/study/`、`web/reports/`、`miniprogram/pages/reviews/` | `003`、`010`（投递记录） |
| **S6 账号课程与配置** | 账号会话、旧空间显式认领、教师资格审核、账号封禁/锁定、7 项参数与审计、建班授权、邀请码、题库导入、作业发布延期与 BR-13、微信换证与扫码（UC-12A～E、UC-13A～D、BR-13） | `server/identity/`（`auth.py`、`accounts.py`、`sessions.py`、`passwords.py`、`governance.py`、`admin.py`、`platform.py`）、`server/courses/routes.py`、`server/settings/`（`routes.py`、`configuration.py`、`models.py`）、`server/wechat/`（`auth.py`、`challenges.py`、`subscriptions.py`、`adapter.py`、`persistence.py`）、`learning/course/`（`assignments.py`、`bank.py`、`bank_excel.py`、`policy.py`、`protection.py`） | `web/src/{identity,admin,courses,classroom}/`、`miniprogram/pages/{login,account,scan,course,assignments}/` | `006`、`007`、`008`、`009`、`010` |
| **S7 错题与同类题** | 错题多源带入、题图压缩与 OCR 校对、分类推荐、修订历史、教师题优先同类题与独立求解复核（UC-14、UC-15） | `learning/mistakes/`（`routes.py`、`records.py`、`images.py`、`suggest.py`、`similar.py`、`similar_generation.py`、`access.py`、`views.py`、`schemas.py`） | `web/mistakes/`、`miniprogram/pages/{mistakes,similar}/` | `011` |

---

## 2. S1～S7 关键跨子系统调用流

以下六条主干链路覆盖 V3.3 全部核心协作路径；其中**所有外部模型、向量编码、OCR 与微信网络调用均与数据库写事务隔离**，并在外部调用前后重验权限与版本。

| 调用流编号与名称 | 参与子系统 | 端到端调用顺序与关键控制点 |
| --- | --- | --- |
| **F1 · 教练出题 → S2 签发判分 → S5 排期 → S3 观察** | S3 → S6 → S2 → S5 → S3 | 1. 客户端调 `POST /coach/runs/{runId}/step`（带 `expectedStep`）。<br>2. S3 短写事务校验归属、S6 权限/BR-13、60 秒 10 次限流（`learning_requests`）并签发 30 秒防并发决策票据 `coach_runs.ticket`。<br>3. 事务外调用 `Chat` 决策（若需查资料则经 S4 检索）。<br>4. S3 写事务内复核票据与来源，遇 `QUIZ` 在 `SAVEPOINT coach_quiz` 内调 S2 `assessment.issue(..., source='COACH', run_id=...)` 签发题卡并写 `coach_steps`，将运行置 `WAITING_ANSWER`。<br>5. 学生调 S2 `POST /attempts/submit`：同一 `BEGIN IMMEDIATE` 事务落 `answers` → 调 S5 `schedule.apply` 结清旧轮并更新 `progress`/`review_rounds` → 写 `coach_outbox`。<br>6. 事务提交后 `redeliver()` 另启独立写事务调 S3 `coach.observe(db, event)` 推进步态并按 `THREE_WRONG > MASTERED > STEP_LIMIT > MODEL_END` 判定结束；若观察失败不撤销已存成绩，后续恢复运行由 `state.reconcile()` 补读。 |
| **F2 · 资料换版与导师问答引用** | S4 → S2 → S6 → S4 | 1. 上传/替换资料时，S4 `versions.upload` 短写事务落 `documents`/`document_versions(PROCESSING)`/`version_originals`；事务外调用 `LibraryEngine.prepare` 提取正文、做全文与跨页脱敏检查（`remote_safe`）并计算 512 维词元向量；短写事务复核 `latest_candidate_id` 与 `generation` 后调用 `engine.store` 写入 `chunks`（仅外部稠密编码器另写 `chunk_bands`，默认 `LocalEncoder` 不写 `chunk_bands`），随后更新 `document_versions.status='READY'` 经 `version_visibility` 将 `chunks.live` 置 `1` 再由 `index_visible` 触发器写入 `chunk_fts`，并切换 `active_version_id`。<br>2. 导师提问 `POST /tutor/ask`：S2 校验限流并先写 `tutor_questions(INCOMPLETE)`。<br>3. 事务外调 S4 `retrieval.search`（仅限当前有权关联库且 `status='READY'` 的版本，向量超 2 秒或故障在原范围回退 FTS5 关键词，至多 4 段、总长 ≤ 4,000 字），同时经 S6 `policy.authorize`/`filter_materials` 过滤受限课程资料。<br>4. 事务外流式输出 SSE `start → delta`，随后在短写事务 `_save(...)` 落库 `tutor_answers`、`tutor_citations`（按固定 `version_id`/`chunk_id` 存历史位置）并签发可选 `card`，再逐帧重验权限与依赖有效性输出 `citation → card → done`。 |
| **F3 · 班级学情报告与 5 人小样本保护** | S5 → S6 → S2/S7 → S5 | 1. 教师请求 `GET /reports/classroom` 或 `POST /reports/classroom/advice`。<br>2. S5 先在事务内调用 S6 `courses.require_course(..., roles=("TEACHER",))` 验当前任课身份；未通过直接拒绝 403，绝不先取统计表。<br>3. S5 从 S6 `membership_history` 还原统计期末学生集合，再聚合 S2 `answers`（每人每点最后有效判分，缺测排除、零分保留）、S7 `mistakes`/`mistake_revisions`（期内确认且按期末最新修订归类）与 S2 `tutor_questions`（主题按不同学生数计）。<br>4. `disclosure.py` 对不足 5 人的细项按同小节同类型或同类合并后再按人去重，并用成员子集位集检测组合差额泄露，防止通过总项相减反推不足 5 人的子组。<br>5. 文字建议请求仅将获准披露的脱敏数值和标准错因类发往事务外 `Chat`，返回前二次验权且拒绝包含虚构数字的建议正文。 |
| **F4 · 错题建档、同类题与同事务作答** | S7 → S6 → S2 → S5/S7 | 1. 学生通过手输、照片（`POST /mistakes/ocr`，先落 `mistake_images` 再释放写锁做 ≤ 4.7 秒本地 Tesseract OCR）或原问题/题卡（`GET /mistakes/source`）校对草稿，可选调 `POST /mistakes/suggest`。<br>2. 本人确认 `POST /mistakes` 在单事务内写 `mistakes`、`mistake_revisions(revision=1)` 与 `mistake_rounds(ordinal=1, round=1, ACTIVE)`，保留服务器追溯的 `assignment_id`/`assignment_point_id`。<br>3. 练习同类题 `POST /mistakes/{id}/similar`：优先调 S6 `bank.available_versions` 按当前权限与 BR-13 过滤并取 1～3 道本班可用教师题；缺额在事务外生成候选题并独立求解（不传初答）复核，冲突每缺额最多再试 1 轮，仍冲突只保留教师题；最后经 S2 `assessment.issue(..., source='SIMILAR', mistake_id=..., assignment_id=...)` 签发。<br>4. 提交答案走 S2 `submission.submit`，同一写事务内顺序写入 `answers`、S5 `progress`/`review_rounds`、并经 `access.update_mistake` 调用 S7 `records.advance` 推进 `mistake_rounds`（答对轮次+1 且 `understood_count+1`，答错轮次归 1）；任一表失败整笔回滚。 |
| **F5 · 作业发布延期与全入口 BR-13 贯穿** | S6 → S2/S3/S4/S5/S7 | 1. 教师在 S6 `assignments.py` 发布作业，固化 `assignment_cards` 选用的 `bank_versions` 教师题版，写审计；有效作业引用的知识点由 `point_in_use()` 阻断目录停用。<br>2. 教师在截止前调用 `POST /assignments/{id}/extend`，插入 `assignment_extensions` 触发器 `apply_extension` 原子校验旧截止与发布人并更新 `assignments.deadline`，同事务写 `audit_events`。<br>3. S6 `policy.visibility()`、`policy.authorize()`、`policy.protected_text()` 与 `policy.filter_materials()` 作为单一策略源，统一接入 S2 签发/提交/重发/回看/导师流、S3 教练、S4 检索与原文回查、S5 独立到期复习（`POST /reviews/{roundId}/practice`）、S7 错题详情与同类题；所有入口均基于服务端持久化来源按最新截止重验。 |
| **F6 · 微信换证、扫码配对与每日提醒** | S6 → S5 → S6 | 1. 登录/绑定：`server/wechat/auth.py` 先在读事务检查会话，事务外用一次性 `code` 调微信 `code2Session` 换取 `subject`（不落 `session_key`），再在写事务校验唯一绑定并签发短期票据、6 位配对码或直接建登录会话。<br>2. 每日摘要：`server/wechat/dispatch.py` 读取 S5 `schedule.due` 计算当前授权到期知识点去重数；事务外获取平台 `access_token`；写事务内按 `(account_id, 北京日期)` 预占 `wechat_deliveries(status='IN_FLIGHT', attempted=1)` 并按乐观锁 `revision` 扣减 `wechat_subscriptions.remaining`；事务外调用微信模板发送；独立事务 `receipt()` 回填 `SENT`/`FAILED`/`UNAUTHORIZED`，任何投递故障均不修改 S5 `review_rounds`。 |

---

## 3. 提供方视角的核心接口与契约索引

### 3.1 外部 HTTP 契约文档索引（均位于 `/api/v1`）

| 契约文档 | 提供方子系统 | 覆盖核心路径与业务范围 |
| --- | --- | --- |
| [M1 资料与路径契约](../contracts/m1.md) | S1、S4 | `/health`、`/session`、`/paths`、`/libraries`、`/libraries/{id}/documents`、`/documents/{id}/{versions*,archive}`、`/versions/{id}/{original,chunks,retry}`、`/paths/{id}/search`、`/courses/{id}/search` |
| [M2 学习与复习契约](../contracts/m2.md) | S2、S3、S5 | `/attempts`、`/attempts/submit`、`/attempts/{id}[/retry]`、`/paths/{id}/cards`、`/reviews*`、`/maps/draft`、`/practice`、`/tutor/{ask,history,citations}`、`/coach/runs*`、`/feedback/reports*` |
| [M3 身份、班级与作业契约](../contracts/m3.md) | S1、S4、S6 | `/auth/*`、`/notifications*`、`/teacher-applications*`、`/admin/{teacher-applications,accounts,settings,audit}`、`/courses*`、`/courses/{id}/{catalog,bank,assignments,libraries,members,invite,leave,assistants}`、`/assignments/{id}[/extend,/attempts]` |
| [M4 微信身份与摘要契约](../contracts/m4-wechat.md) | S5、S6 | `/wechat/{status,login,confirm,bind,qr,qr/preview,qr/confirm,qr/poll,qr/cancel,subscription/challenge,subscription}` |
| [M4 学情报告契约](../contracts/m4-reports.md) | S5 | `/reports/{scopes,personal,classroom,personal.pdf,personal/advice,classroom/advice}` |
| [M4 错题与同类题契约](../contracts/m4-mistakes.md) | S7 | `/mistakes/{source,ocr,images/{id},suggest}`、`/mistakes`、`/mistakes/{id}`、`/mistakes/{id}/similar` |
| [资料处理协议定义](../contracts/materials.py) | S4 | `Original`、`Chunk`、`Parsed` 数据结构与 `LibraryEngine` 协议（`prepare`、`store`、`search`） |

### 3.2 关键进程内跨子系统接口契约

| 提供方 | 接口签名 / 入口 | 关键入参约束 | 成功返回 / 副作用 | 典型错误与保护行为 |
| --- | --- | --- | --- | --- |
| **S4** (`contracts/materials.py`) | `LibraryEngine.prepare(original)` / `store(db, original, parsed)` / `search(db, query, allowed_version_ids, limit=4)` | `prepare` 必在事务外；`store` 复用调用方写事务；`allowed_version_ids` 仅含调用方已验权的生效版 | 返回 `Parsed(status, chunks)` / 写入 `chunks`（外部稠密编码器另写 `chunk_bands`；生效置 `READY` 后由触发器写 `chunk_fts`） / 返回 `{method, hits}` | `NEEDS_OCR`、`PENDING_INDEX`、`FAILED`；进程内检索失败返回 `{"code": "RETRIEVAL_UNAVAILABLE"}`（由 `server/retrieval.py` 映射为 HTTP `503 RETRIEVAL_UNAVAILABLE`）；超时 > 2 秒自动原范围降级关键词 |
| **S2** (`server/assessment`) | `issue(db, *, learner_id, scope_id, point_id, card, source, now, assignment_id=None, mistake_id=None, run_id=None)` | 在调用方写事务内调用；计分题须含非空 `correctAnswer` | 写入 `card_versions`（若新题）与 `attempts`，返回公开 `Card` 字段 | `403 ACCESS_DENIED`、`409 CARD_UNAVAILABLE`、`422` 缺失判分依据 |
| **S2** (`server/assessment/submission.py`) | `submit(db, learner_id, attempt_id, answer, now)` | 显式写事务内；客户端仅传 `attemptId` 与非空 `answer`（1～4000 字） | 同事务写 `answers`、S5 进度排期、S7 错题轮次、S3 `coach_outbox`，返回按权过滤的 `Feedback` | `422 EMPTY_ANSWER`、`409 ATTEMPT_CONFLICT`（异答）、`409 SUBMISSION_CLOSED`（未开始或已过截止超期）、`403`（失权/受限）、`503 STORAGE_UNAVAILABLE` |
| **S5** (`server/review/schedule.py`) | `apply(db, binding, scheduled, now)` / `deactivate(db, scope_id, point_id, now)` / `counts(db, learner_id, scope_id, start, end, now=now)` | `apply` 仅接有效判分 `correct`/`incorrect`；`counts` 使用左闭右开 UTC 毫秒 | 结清至多 1 轮并开唯一新 `SCHEDULED` 轮 / 停用置 `CANCELLED` / 按首次实际到期重算分母分子 | 写行数不等于 1 抛 `IntegrityError` 触发整笔回滚；查询绝无写副作用 |
| **S3** (`learning/coach/state.py`) | `observe(db, event)` / `reconcile(db, run, now)` | 仅消费已提交 `answers` 对应的 `saved_event`，核对 8 项绑定字段 | 更新 `coach_steps.observed_at/result` 与 `coach_runs` 状态，按优先级判定结束 | 伪造/旧运行/未提交事件直接返回 `False` 不推进；失败由 `reconcile` 补读 |
| **S7** (`learning/mistakes/records.py`) | `advance(db, binding, result, now)` | 须在 `submission.submit` 写事务内调用，限 `SIMILAR`/`REVIEW` 来源且匹配 `scope_id`/`point_id`/`assignment_id` | 结清当前 `ACTIVE` 错题轮并开下一条 `ordinal+1`（答对 `round+1`、答错 `round=1`） | 不满足归属抛 `403`，行变更异常抛 `IntegrityError` 连带回滚作答与排期 |
| **S6** (`server/identity`、`server/courses`) | `require_account`、`require_admin`、`require_course(db, learner, scope, roles=...)`、`audit(...)`、`platform.{provision,establish}` | 每次读写与外部调用后在当前事务重查数据库状态 | 返回有效账号或本班角色，业务与审计同事务提交 | `401 SESSION_REQUIRED/LOGIN_REQUIRED`、`403 ACCESS_DENIED/ACCOUNT_DISABLED`、`409 SESSION_CHANGED` |
| **S6** (`learning/course/policy.py`) | `visibility(db, binding, now)`、`authorize(...)`、`protected_text(...)`、`filter_materials(...)` | 强制使用服务端持久化的 `assignment_id` 与 UTC 毫秒 `now` | 依次返回 `Visibility(can_submit, can_explain)`、`dict{"restricted", "assignmentId", "hint"}`、`bool`、`list[str]` | 权限不足或状态不可判定时默认拒绝（Fail-Closed） |

### 3.3 统一错误码与 HTTP 状态约定

所有异常经 `server/http.py` 统一转换为 `{"code": "...", "message": "..."}`，不回显内部堆栈、本机路径、凭据或受限原文：

- `401`：未建立会话或未登录（`SESSION_REQUIRED`、`LOGIN_REQUIRED`）。
- `403`：无权访问、跨班/跨人越权、账号禁用或来源受限（`ACCESS_DENIED`、`ACCOUNT_DISABLED`、`ORIGIN_DENIED`、`ANSWER_RESTRICTED`）。
- `409`：乐观锁修订冲突、同标识异答、步数冲突、过期候选、绑定冲突、跨标签换号（`REVISION_CONFLICT`、`ATTEMPT_CONFLICT`、`STEP_CONFLICT`、`STALE_CANDIDATE`、`BINDING_CONFLICT`、`SESSION_CHANGED`、`CONFIRM_CONFLICT`、`QR_CANCELLED`）。
- `410`：资源已过期或原件/来源不可用（`SOURCE_UNAVAILABLE`、`QR_EXPIRED`）。
- `413` / `422`：文件超限（资料 > 20 MiB、证明 > 5 MiB、错题图 > 2 MB）或输入语义不合法（空答案、非法日期、非支持类型、配对码不匹配，以及管理员在 `server/settings/routes.py` 切换未获准或未就绪对话型号返回的 `422 MODEL_UNAVAILABLE`）。
- `423`：账号连续输错密码后临时锁定（`ACCOUNT_LOCKED`，默认连续 5 次锁 15 分钟）。
- `429`：同一学习者 60 秒内主动问答与教练请求超过 10 次（`RATE_LIMITED`，不影响交卷）或微信登录/配对频控（`WECHAT_RATE_LIMIT`）。
- `503`：存储写入故障或外部生成/检索服务不可用（`STORAGE_UNAVAILABLE`、`STORE_FAILED`、外部生成不可用时的 `503 MODEL_UNAVAILABLE`、`RETRIEVAL_UNAVAILABLE`；区别于系统设置校验拒绝的 `422 MODEL_UNAVAILABLE`）。

---

## 4. 关键写事务边界与原子回滚机制

### 4.1 持久化并发与事务基线

[server/db.py](../server/db.py) 统一管理数据库连接：

- 每次连接强制执行 `PRAGMA foreign_keys = ON`，只读事务追加 `PRAGMA query_only = ON`，超时 10 秒。
- 所有写事务以 `BEGIN IMMEDIATE` 开启，在单写实例 SQLite WAL 下串行化并发写入；任何异常（含 `IntegrityError`、`ApiError`、`BaseException`）自动执行 `rollback()`。
- **严禁在写事务内等待外部调用**：所有 LLM 对话/流式生成、向量编码、OCR 识别、DeepSeek `/models` 查询及微信 HTTPS 换证/发消息均拆分为「短事务前检 → 事务外调用 → 短事务复核落库」三段式，杜绝长时间占锁与半提交状态。
- **静默写保护**：关键写入均校验 `cursor.rowcount == 1`（或 `server/wechat/persistence.py` 的 `write_one` / `ensure_none`），防止触发器或竞态导致漏写却返回成功。

### 4.2 核心写事务清单

| 业务操作 | 代码入口 | 单写事务涉及核心表 | 原子回滚与补偿机制 | 外部调用剥离规则 |
| --- | --- | --- | --- | --- |
| **统一题卡判分** | `server/assessment/submission.py: submit` → `_persist` → `schedule.apply` → `records.advance` | `answers`、`review_rounds`、`progress`、`mistake_rounds`（关联错题且有效判分时）、`coach_outbox`（教练原题时） | 任一表写入失败或 `rowcount != 1` 全事务回滚，所有表保持原快照；同标识同答直接读已有快照重验可见性返回 | 判分纯本地规则无外调；教练观察 `redeliver()` 在判分提交后另启独立事务，失败留 `coach_outbox` 待补同步 |
| **复习改期** | `server/review/schedule.py: reschedule` | `review_reschedules`、`review_rounds` | 校验 `due_at > now`，先记改期流水再更新 `due_at` 并锁存已发生的 `first_due_at`，任一失败回滚保留旧计划 | 无外部调用 |
| **路径修订与停用知识点** | `server/workspace.py: save_map`、`learning/course/catalog.py` | `paths`/`course_catalogs`、`modules`、`points`、`scope_libraries`、`path_revisions`、`review_rounds`（置 `CANCELLED`）、`coach_runs`（置 `FAILED/POINT_INACTIVE`） | 校验 `revision` 乐观锁；有效作业引用点阻断停用；序号先偏移再重排保证唯一约束不冲突；失败原图与排期不变 | 地图草稿生成（`maps.py`）完全在事务外完成，确认后才进入修订写事务 |
| **错题确认、修订与删除** | `learning/mistakes/routes.py: confirm`、`revise`、`remove` | `mistakes`、`mistake_revisions`、`mistake_rounds` | 确认同事务写主表、修订 1、首轮（`ordinal=1, round=1`），`client_id` 幂等防重；删除同事务标 `deleted_at` 并取消活跃 `mistake_rounds`，保留历史与个人排期 | 照片先单事务落 `mistake_images` 后释放写锁做 Tesseract OCR；分类推荐与同类题生成均在事务外执行 |
| **资料上传、补建与版本切换** | `server/versions.py: upload`、`retry`、`_install` | 短事务 1：`documents`、`document_versions`、`version_originals`<br>短事务 2：`chunks`、`chunk_bands`（仅外部稠密编码器）、`document_versions`、`documents`、`chunk_fts`（状态置 `READY` 后由 `version_visibility` + `index_visible` 触发器写入） | 短事务 2 复核 `latest_candidate_id` 与 `generation` 防止旧候选晚到覆写；切版失败回滚后单事务标 `FAILED/STORE_FAILED`，旧生效版丝毫不受影响 | `engine.prepare()` / `engine.rebuild()`（PDF 解析、OCR、切分、脱敏、向量化）全在事务外执行 |
| **教练单步推进与出题** | `learning/coach/routes.py: advance`、`issue_quiz` | 短事务 1：`learning_requests`、`coach_runs`（抢占 `ticket`）<br>短事务 2：`card_versions`、`attempts`、`coach_steps`、`coach_runs` | `issue_quiz` 用 `SAVEPOINT coach_quiz` 原子包裹题卡签发与步骤写入，出题失败仅回滚该保存点并把运行标为 `FAILED/INVALID_CARD` | 模型决策与资料检索在两次短事务之间执行，通过 30 秒 `ticket` 隔离迟到响应 |
| **微信首次建档与双端配对** | `server/wechat/auth.py: confirm`、`poll` | `learners`、`accounts`、`wechat_bindings`、`account_sessions`、`audit_events`、`wechat_challenges` | 单事务内完成建档、唯一绑定、审计与会话签发并核销挑战；绑定配对码错 5 次先提交作废状态再返回 409 | `code2Session` 换证在事务外执行，换证前后均重新校验会话与目标归属 |
| **微信每日到期摘要** | `server/wechat/dispatch.py: _deliver`、`receipt` | 短事务 1：`wechat_deliveries`、`wechat_subscriptions`<br>短事务 2：`wechat_deliveries`、`wechat_subscriptions`（仅 `UNAUTHORIZED` 清旧余量） | 短事务 1 凭 `(account_id, day)` 唯一占坑并按 `revision` 乐观锁扣次，未提交绝不发消息；进程中断致结果未知时保留 `attempted=1` 不盲目重发，绝不触碰 `review_rounds` | 获取 `access_token` 与调用模板发送接口均在写事务外 |
| **身份审核、参数变更与作业延期** | `server/identity/governance.py`、`server/settings/routes.py`（`configuration.py` 负责参数模型校验与只读配置查询）、`learning/course/assignments.py` | 审核：`teacher_applications`、`accounts`、`notifications`、`audit_events`<br>参数：`system_settings`、`audit_events`<br>延期：`assignment_extensions`、`assignments`、`audit_events` | 业务变更与审计同事务提交；参数凭 `revision` 防并发覆盖；延期由 `apply_extension` 触发器保证旧期限与发布人一致，否则整笔中止 | 管理员读取/保存参数时查询 DeepSeek `/models` 在写事务外执行，提交前重查权限与配置 |

---

## 5. 11 个 SQLite 迁移（`001`～`011`）表结构与约束全景

下表逐迁移核对仓库真实 SQL 文件中的每一张核心表、主键（PK）、外键（FK）、唯一约束/部分唯一索引（UNIQUE）及关键校验触发器（CHECK / TRIGGER）。数据库另由 `server/migrate.py` 维护 `schema_migrations` 记录已应用版本。

### 5.1 `001_workspace.sql`（个人学习空间、路径地图与资料版本）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 关键索引 / CHECK |
| --- | --- | --- | --- |
| `learners` | `id` | — | 学习者主键独立于账号与会话，绑定账号不迁移学习历史 |
| `sessions` | `token_hash` | `learner_id → learners(id)` | 仅存会话哈希；`CHECK(expires_at > created_at)` |
| `scopes` | `id` | — | `kind IN ('PATH','COURSE')`；`UNIQUE(id, kind)` |
| `paths` | `id` | `owner_id → learners(id)`；`(id, kind) → scopes(id, kind)` | `kind = 'PATH'`；`revision >= 1`；`topic` 1～120 字 |
| `modules` | `id` | `scope_id → scopes(id)` | `UNIQUE(scope_id, id)`、`UNIQUE(scope_id, ordinal)` |
| `points` | `id` | `scope_id → scopes(id)`；`(scope_id, module_id) → modules(scope_id, id)` | `type IN ('记忆','流程','概念','设计')`；`UNIQUE(scope_id, id)`、`UNIQUE(scope_id, module_id, ordinal)` |
| `libraries` | `id` | `owner_id → learners(id)` | `name` 1～120 字 |
| `scope_libraries` | `(scope_id, library_id)` | `scope_id → scopes(id)`；`library_id → libraries(id) ON DELETE RESTRICT` | `UNIQUE(scope_id, ordinal)`；被关联的资料库禁止直接删除 |
| `path_revisions` | `(path_id, revision)` | `path_id → paths(id)` | `CHECK(json_valid(snapshot))` 保存当时路径快照 |
| `documents` | `id` | `library_id → libraries(id) ON DELETE CASCADE`；`(id, active_version_id)` 与 `(id, latest_candidate_id)` 延迟 FK → `document_versions(document_id, id)` | 延迟复合外键禁止将版本指针跨文档切换 |
| `document_versions` | `id` | `document_id → documents(id) ON DELETE CASCADE` | `UNIQUE(document_id, id)`、`UNIQUE(document_id, version_number)`；部分唯一索引 `one_active_version(document_id) WHERE status='READY'` 确保单文档至多一个生效版 |
| `version_originals` | `version_id` | `version_id → document_versions(id) ON DELETE CASCADE` | `CHECK(length(content) BETWEEN 1 AND 20971520)`（≤ 20 MiB），与业务表同库同点备份 |

### 5.2 `002_materials.sql`（资料片段、向量桶与 FTS5 索引）

| 对象名 | 主键 / 结构 | 关键外键（FK） | 唯一约束 / 触发器与可见性规则 |
| --- | --- | --- | --- |
| `chunks` | `id` | `version_id → document_versions(id) ON DELETE CASCADE` | `search_id INTEGER NOT NULL UNIQUE`（`VACUUM` 后仍稳定）；`UNIQUE(version_id, ordinal)`；页码（PDF）与起止段号（MD/TXT）互斥校验；`vector` 与 `encoder` 成对非空且 4 字节对齐；`remote_safe`/`live` ∈ `{0,1}` |
| `chunk_bands` | `(bucket, chunk_id)` (`WITHOUT ROWID`) | `chunk_id → chunks(id) ON DELETE CASCADE` | 稠密向量投影桶召回索引 |
| `online_terms` / `chunk_fts` | 视图 + FTS5 虚表 | 内容源自 `online_terms`（`WHERE live=1`） | 4 个触发器 `version_visibility`、`index_visible`、`unindex_archived`、`unindex_deleted` 联动保证仅 `status='READY'` 的片段参与新检索，历史与下架版自动移出 FTS5 但保留 `chunks` 原文回查 |

### 5.3 `003_assessment.sql`（题卡版本、作答、个人进度与复习历史）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 关键索引 / CHECK |
| --- | --- | --- | --- |
| `card_versions` | `id` | `(scope_id, point_id) → points(scope_id, id)`；`replacement_id → card_versions(id)`；`created_by → learners(id)` | `UNIQUE(scope_id, point_id, id)`；非 `OPEN` 题必须有非空 `correct_answer`；`RETIRED` 与 `replacement_id` 双向绑定 |
| `attempts` | `id` | `learner_id → learners(id)`；`(scope_id, point_id, card_version) → card_versions(scope_id, point_id, id)`；`(parent_attempt_id, learner_id, scope_id, point_id) → attempts(...)` | `UNIQUE(id, learner_id, scope_id, point_id)`；按来源强校验 `COACH` 必带 `run_id`、`ASSIGNMENT` 必带 `assignment_id`、`SIMILAR` 必带 `mistake_id` |
| `answers` | `sequence` (`AUTOINCREMENT`) | `attempt_id → attempts(id)` | `attempt_id UNIQUE` 防同作答标识二次判分；`sequence` 保证同毫秒提交全序；`mastery`(0～100) 与 `factor`(≥130) 整数存储避免浮点误差 |
| `progress` | `(learner_id, scope_id, point_id)` | `learner_id → learners(id)`；`(scope_id, point_id) → points(scope_id, id)`；`last_attempt_id → answers(attempt_id)` | 按学习者、范围、知识点三元组严格隔离，每点至多一条当前进度 |
| `review_rounds` | `id` | `(learner_id, scope_id, point_id) → progress(...)`；`opened_by`/`completed_by → answers(attempt_id)` | `opened_by UNIQUE`、`completed_by UNIQUE`（每次作答至多开一轮、结清一轮）；部分唯一索引 `one_current_round(learner_id, scope_id, point_id) WHERE status='SCHEDULED'` 确保单点至多一条待复习计划 |
| `review_reschedules` | `sequence` (`AUTOINCREMENT`) | `round_id → review_rounds(id)`；`changed_by → learners(id)` | `CHECK(new_due_at > changed_at)` 仅允许改至未来时刻并完整留痕 |
| `coach_outbox` | `attempt_id` | `attempt_id → answers(attempt_id)` | 记录未确认的教练观察事件，供事务外投递与重启补读 |

### 5.4 `004_tutor.sql`（限流窗口、导师问答、引用与内容报错）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 关键索引 / CHECK |
| --- | --- | --- | --- |
| `learning_requests` | `id` | `learner_id → learners(id)` | `activity IN ('TUTOR','COACH')`；索引 `(learner_id, requested_at)` 支撑滚动 60 秒 10 次限流 |
| `tutor_questions` | `id` | `learner_id → learners(id)`；`(scope_id, point_id) → points(scope_id, id)`；`retry_of → tutor_questions(id)`；`context_attempt_id → attempts(id)` | 区分 `status`（`INCOMPLETE`/`COMPLETE`/`DEGRADED`）、`method` 与 `retrieval` |
| `tutor_answers` | `id` | `question_id → tutor_questions(id)`；`attempt_id → attempts(id)` | `question_id UNIQUE`、`attempt_id UNIQUE`；`dependencies` JSON 数组保存全部送模依赖 |
| `tutor_citations` | `id` | `answer_id → tutor_answers(id)`；`library_id`/`document_id`/`version_id`/`chunk_id` 均设 `ON DELETE RESTRICT` | `UNIQUE(answer_id, number)`（`number` 1～4）、`UNIQUE(answer_id, chunk_id)`；`RESTRICT` 防止仍在引用的版本/片段被级联破坏 |
| `learning_reports` | `id` | `learner_id → learners(id)`；`(scope_id, point_id) → points(scope_id, id)`；`answer_id → tutor_answers(id)`；`attempt_id → attempts(id)` | `CHECK((answer_id IS NULL) <> (attempt_id IS NULL))` 二选一报错；记录停推、修订与复核状态 |
| `blocked_generations` | `(scope_id, point_id, stem_key)` | `report_id → learning_reports(id)`；`(scope_id, point_id) → points(scope_id, id)` | 阻止被报错题干换个题版标识重新推荐 |

### 5.5 `005_coach.sql`（AI 教练运行与步骤状态机）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 触发器 |
| --- | --- | --- | --- |
| `coach_runs` | `id` | `learner_id → learners(id)`；`(scope_id, point_id) → points(scope_id, id)`；`context_attempt_id → attempts(id)` | 部分唯一索引 `coach_active(learner_id, scope_id, point_id) WHERE status IN ('RUNNING','WAITING_ANSWER')` 确保单点至多一个活跃运行；终态与结束原因全枚举强校验；`ticket`/`expires_at` 仅允许在 `RUNNING` 时持有 |
| `coach_steps` | `(run_id, number)` | `run_id → coach_runs(id)`；`attempt_id → attempts(id)`；`card_version → card_versions(id)`；`review_id → attempts(id)`；`chunk_id → chunks(id) ON DELETE RESTRICT` | `attempt_id UNIQUE`；`number` 1～12；动作与附加字段（`QUIZ`→题卡、`REVIEW`→错答、`SEARCH`→片段）成对强约束 |
| 触发器 | `coach_attempt_owner`、`coach_quiz_binding` | 挂接于 `attempts` 与 `coach_steps` | 强制首次教练出题必须归属同一人、同范围、同点、同作业来源且 `status='RUNNING'` 且步号严格连续 `step_count+1` |

### 5.6 `006_identity.sql`（账号、审批、审计、教学班与课程资料隔离）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 触发器 |
| --- | --- | --- | --- |
| `accounts` | `id` | `learner_id → learners(id)` | `learner_id UNIQUE`（账号与学习者一一映射）、`username UNIQUE COLLATE NOCASE`；失败次数、阈值、锁定时长成组约束 |
| `account_sessions` | `token_hash` | `account_id → accounts(id)`；`guest_id → learners(id)` | `guest_id UNIQUE`（防止双端同时抢占认领同一访客空间）；支持 `revoked_at` 立即失效 |
| `teacher_applications` | `id` | `account_id`/`reviewer_id → accounts(id)` | 部分唯一索引 `pending_application(account_id) WHERE status='PENDING'` 确保同一人至多一份待审；`reviewer_id <> account_id` 禁止自审；证明 ≤ 5 MiB |
| `notifications` | `id` | `account_id → accounts(id)` | 索引 `(account_id, created_at DESC)` |
| `audit_events` | `id` | `actor_id → accounts(id)` | `reason` 非空，`before_json`/`after_json` JSON 合法性校验，无自动过期清理策略 |
| `courses` | `id` | `id → scopes(id)`；`teacher_id → learners(id)` | 触发器 `ensure_course_scope` 强制 `scopes.kind='COURSE'` |
| `course_members` | `(course_id, learner_id)` | `course_id → courses(id)`；`learner_id → learners(id)` | 主键 `(course_id, learner_id)`（经 `accounts.learner_id` 唯一对应账号）防重复入班；部分唯一索引 `one_teacher(course_id) WHERE role='TEACHER'` 确保每班唯一任课教师 |
| `assistant_grants` | `(course_id, learner_id)` | `(course_id, learner_id) → course_members(...) ON DELETE CASCADE` | 记录授权前是否为学生（`prior_student_at`）以供撤销恢复 |
| `membership_history` | `sequence` (`AUTOINCREMENT`) | `course_id → courses(id)`；`learner_id`/`changed_by → learners(id)` | `CHECK(old_role IS NOT new_role)` 供班级报告按时点还原学生范围 |
| `course_invites` | `code` | `course_id → courses(id)` | 固定 6 位数字（`GLOB` 校验保留前导零）；部分唯一索引 `one_current_invite(course_id) WHERE revoked_at IS NULL` 确保每班仅一个当前有效码 |
| `course_libraries` | `library_id` | `course_id → courses(id)`；`library_id → libraries(id) ON DELETE CASCADE` | 触发器 `restrict_library_link` 挂接于 `scope_libraries`，严禁课程挂载非本班库或私人路径挂载课程库 |

### 5.7 `007_settings.sql`（全局系统参数）

| 表名 | 主键（PK） | 关键约束与默认值 |
| --- | --- | --- |
| `system_settings` | `id`（`CHECK(id=1)` 单行表） | `revision >= 1`、`login_attempts` 1～100（默认 5）、`lock_minutes` 1～1440（默认 15）、`coach_steps` 1～12（默认 12）、`mastery_threshold` `(0,1]`（默认 0.80）、`chunk_size` 1～4000（默认 800）、`chunk_overlap >= 0 AND chunk_overlap < chunk_size`（默认 80） |

### 5.8 `008_catalog.sql`（课程三级目录与不可变教师题库）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / 触发器 |
| --- | --- | --- | --- |
| `course_catalogs` | `course_id` | `course_id → courses(id)` | `revision >= 1` 乐观锁 |
| `course_chapters` | `id` | `course_id → course_catalogs(course_id)` | `UNIQUE(course_id, id)`、`UNIQUE(course_id, ordinal)` |
| `course_sections` | `module_id` | `(course_id, chapter_id) → course_chapters(...)`；`(course_id, module_id) → modules(scope_id, id)` | 节复用 `modules`，确保知识点沿用同一 `scope_id` 主键 |
| `bank_versions` | `card_version` | `card_version → card_versions(id)`；`previous_version → bank_versions(card_version)` | `previous_version UNIQUE` 构成修订链；3 个触发器 `bank_course_guard`（限本班 `TEACHER` 题）、`keep_bank_version`、`keep_bank_content` 保证已登记教师题版绝对不可篡改 |
| `bank_previews` | `id` | `(course_id, learner_id) → course_members(...) ON DELETE CASCADE` | 仅暂存校验通过的 1～1000 条 JSON 预览，不存原工作簿 |

### 5.9 `009_assignments.sql`（作业固化题版与延期链）

| 表名 / 索引 | 主键（PK） | 关键外键（FK） | 唯一约束 / 触发器 |
| --- | --- | --- | --- |
| `assignments` | `id` | `scope_id → courses(id)`；`published_by → learners(id)` | `UNIQUE(scope_id, id)`；`CHECK(deadline > starts_at AND deadline > published_at)`；`hint_mode` 默认 `1` |
| `assignment_cards` | `(assignment_id, card_version)` | `card_version → bank_versions(card_version)`；`(scope_id, assignment_id) → assignments(scope_id, id)`；`(scope_id, point_id, card_version) → card_versions(scope_id, point_id, id)` | `UNIQUE(assignment_id, ordinal)`；固化发布时教师题版，防跨班/跨点混用 |
| `attempts` 附加唯一索引 | `first_assignment_card` | — | `UNIQUE(learner_id, assignment_id, card_version) WHERE source='ASSIGNMENT' AND parent_attempt_id IS NULL` 防并发领取多份首轮作业卡 |
| `assignment_extensions` | `(assignment_id, old_deadline)` | `assignment_id → assignments(id)`；`changed_by → learners(id)` | `CHECK(changed_at < old_deadline AND old_deadline < new_deadline)`；触发器 `apply_extension` 强制以原截止与发布人条件原子更新 `assignments.deadline`，冲突直接 `ABORT` |

### 5.10 `010_wechat.sql`（微信绑定、短期挑战、订阅与每日投递占坑）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / CHECK |
| --- | --- | --- | --- |
| `wechat_bindings` | `(app_id, account_id)` | `account_id → accounts(id)` | `UNIQUE(app_id, subject)` 实现同一应用内账号与微信身份双唯一；绝不存 `session_key` 或原始 `code` |
| `wechat_spent_codes` | `code_hash` | — | 防一次性 `wx.login` code 重放 |
| `wechat_challenges` | `digest` | `account_id → accounts(id)` | 仅存令牌与配对码哈希；`purpose IN ('NEW','LOGIN','BIND','GRANT')`；`pairing_errors` 0～5 限制 |
| `wechat_subscriptions` | `(app_id, account_id)` | `(app_id, account_id) → wechat_bindings(app_id, account_id)` | `remaining >= 0`、`revision > 0` 乐观锁保护授权扣次与退订 |
| `wechat_deliveries` | `id` | `account_id → accounts(id)` | `UNIQUE(account_id, day)` 按账号与北京自然日唯一占坑；`CHECK((status='IN_FLIGHT')=(completed_at IS NULL))`；`attempted=1` 锁定同日防重发 |

### 5.11 `011_mistakes.sql`（错题原图、确认稿、修订史与练习轮次）

| 表名 | 主键（PK） | 关键外键（FK） | 唯一约束 / CHECK |
| --- | --- | --- | --- |
| `mistake_images` | `id` | `learner_id → learners(id)`；`scope_id → courses(id)` | `UNIQUE(id, learner_id, scope_id)`；限 JPEG/PNG 且 ≤ 2,000,000 字节 |
| `mistakes` | `id` | `learner_id → learners(id)`；`scope_id → courses(id)`；`point_id`/`source_point_id`/`assignment_point_id` 均带 `scope_id` 复合 FK → `points`；`(scope_id, assignment_id) → assignments`；`(attempt_id, learner_id, scope_id, source_point_id)` 与 `(assignment_attempt_id, learner_id, scope_id, assignment_point_id)` 复合 FK → `attempts(id, learner_id, scope_id, point_id)`（绑定不可变原签发点，改分类 `point_id` 不破坏作业溯源）；`(image_id, learner_id, scope_id) → mistake_images` | `UNIQUE(learner_id, client_id)` 支持确认重试幂等；`image_id UNIQUE` 防一图多绑；复合外键在数据库层彻底锁死跨人/跨班盗用题图或作答来源 |
| `mistake_revisions` | `(mistake_id, revision)` | `(mistake_id, scope_id) → mistakes(id, scope_id)`；`(scope_id, point_id) → points(scope_id, id)` | 保留每次更正的题干、答案、知识点与错因快照，供学情报告按历史还原 |
| `mistake_rounds` | `(mistake_id, ordinal)` | `mistake_id → mistakes(id)`；`opened_by → answers(attempt_id)` | `opened_by UNIQUE`；部分唯一索引 `one_active_mistake_round(mistake_id) WHERE status='ACTIVE'` 确保每条错题至多一个活跃练习轮；`ordinal=1` 与 `opened_by IS NULL` 对应 |

---

## 6. 防重与隔离典型反例对照

| 异常 / 越权反例场景 | 拦截所在数据库约束 / 触发器 / 事务守卫 | 预期结果 |
| --- | --- | --- |
| **同一作答标识并发重判或篡改答案** | `attempts.id` 主键 + `answers.attempt_id UNIQUE` + `BEGIN IMMEDIATE` + `submission.submit` 原文比对 | 同答仅首次写入并返回原快照（200）；异答直接拦截（`409 ATTEMPT_CONFLICT`） |
| **单人同点并发或跨端产生两条待复习排期** | `review_rounds` 部分唯一索引 `one_current_round(learner_id, scope_id, point_id) WHERE status='SCHEDULED'` | 同点永远至多一条活跃排期；已到期有效判分结清旧轮再开新轮 |
| **旧候选资料解析晚到覆写当前生效版** | `documents` 延迟复合 FK + `one_active_version` 部分唯一索引 + `_install()` 复核 `latest_candidate_id` 与 `generation` | 晚到旧候选被拒（`409 STALE_CANDIDATE`），生效版与历史引文完好 |
| **学生重复加入同一教学班或双教师冲突** | `course_members` 主键 `(course_id, learner_id)` + `one_teacher(course_id) WHERE role='TEACHER'` | 重复入班幂等返回原班级不建重复成员；每班绝不产生第二名任课教师 |
| **课程资料库挂接到私人路径或其他班级** | `course_libraries` + `scope_libraries` 上触发器 `restrict_library_link` | 数据库层直接 `ABORT ('library outside scope')`，跨范围关联不可能入库 |
| **已发布作业后的教师题内容被后台改写** | `bank_versions` 触发器 `keep_bank_version`、`keep_bank_content` | 原题版不可原地修改；修订只能新建 `card_version`，历史作业与判分依据零污染 |
| **过期后强行延期或并发覆盖作业截止时间** | `assignment_extensions` 主键 `(assignment_id, old_deadline)` + `CHECK(changed_at < old_deadline)` + 触发器 `apply_extension` | 已过截止或旧值过时直接 `ABORT`，保持原有效期限不变 |
| **同一微信每日摘要被并发调度重复发送** | `wechat_deliveries` `UNIQUE(account_id, day)` + `attempted=1` 占位 + `wechat_subscriptions.revision` 乐观锁 | 每日北京自然日仅允许占坑一次；结果未知保留 `attempted=1` 不盲目补发 |
| **重放已用 `wx.login` code 或盗用他人错题图** | `wechat_spent_codes(code_hash PK)` + `mistakes` 复合外键 `(image_id, learner_id, scope_id) → mistake_images` | 重放 `code` 被拒；跨人/跨班引用题图或作答在应用层与外键层双重拦截 |
| **单人同时发起两份教师资格申请或管理员自审** | `teacher_applications` `pending_application(account_id) WHERE status='PENDING'` + `CHECK(reviewer_id <> account_id)` | 同一时间仅一份待审，且审批人绝不能等于申请人 |
| **同一知识点下同时开启两个活跃 AI 教练** | `coach_runs` 部分唯一索引 `coach_active(learner_id, scope_id, point_id) WHERE status IN ('RUNNING','WAITING_ANSWER')` + `coach_quiz_binding` | 每人每范围每点至多一个活跃教练，旧运行或伪造作答无法推进新步 |
| **错题轮次更新失败但成绩与排期已提交** | `submission.submit` 单一 `BEGIN IMMEDIATE` 事务 + `records.advance` `rowcount == 1` 断言 | 任一步写失败抛出异常触发全事务 `rollback()`，返回 503，关联写入表（`answers`、`review_rounds`、`progress`、`mistake_rounds`、`coach_outbox`）零变更 |
