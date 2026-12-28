# 身份与班级服务

所有 HTTP 入口位于 `/api/v1`。在同一站点先使用 `GET /session` 建立个人会话，再调用 `GET /auth/me`。会话由 HttpOnly、SameSite=Strict Cookie 携带，HTTPS 下附加 Secure。Web 请求可用 `X-MP-Learner` 声明页面已载入的学习者标识，服务端只比较会话是否变更。标识不符返回 409 SESSION_CHANGED，调用方应清空旧内容重新加载。该头本身不授予访问权。

## 部署与归属

在仓库根目录设置 `MP_DB` 指向目标库。按[备份恢复手册](../../deploy/backup.md)备份并在独立库验证，执行 `make migrate`，然后创建管理员。以下命令交互输入密码。自动化环境可在末尾追加 `--password-stdin` 并通过受保护的标准输入提供一行，切勿写进命令行、日志或仓库。

~~~sh
.venv/bin/python -m server.identity.admin create --username admin-demo --display-name 管理员
~~~

升级保留旧学习者、会话与历史。持有效访客会话注册或登录后，若访客有记录且当前账号空间空白，`canClaim` 为真。确认后账号指向原学习者，轮换会话，旧令牌失效。若两边均有记录，`claimConflict` 为真，禁止合并。未关联时在原会话到期前正常退出可回到访客空间。密码重置、禁用或撤销后不能使用已失效的登录凭据转移旧空间。旧数据保持隔离，只有仍有效的原访客会话能重新发起关联。所有原凭据都失效时须线下核实归属，不接受凭学习者标识或口头声明自行认领。回退需先停写，核对升级后的增量，使用升级前快照与对应版本，禁止在已写入账号的数据库上直接降级。

## HTTP 接口

时间采用含时区的 ISO 8601 字符串。列表返回 `{items}`，未设置的可选值为 null。成功默认 200，新增账号、申请、班级、资料库返回 201。

| 方法与路径 | 输入与输出 |
| --- | --- |
| GET /session | 保持 M1 的 `{learnerId}` |
| GET /auth/me | `{learnerId,account,qualification,application,canClaim,claimConflict}`，账号含 id、username、displayName、isAdmin |
| POST /auth/register、/auth/login | `{username,password}`，注册另带 displayName。返回本人身份。账号 3～40 字符，可用汉字、英数和 `_.@-`，显示名 1～60，密码 8～128 个字符，保留原始空白但拒绝全空白 |
| POST /auth/claim、/auth/logout | 认领传 `{confirm:true}`，退出无请求体。返回轮换后的身份 |
| POST /teacher-applications | multipart，statement 为 1～1000 字说明，proof 为不超过 5 MiB 的 PDF、JPEG、PNG，返回申请 |
| GET /teacher-applications/{id}/proof | 申请人或管理员读取二进制证明 |
| GET /admin/teacher-applications | status 可筛选 PENDING、APPROVED、REJECTED。申请含 id、accountId、username、displayName、status、statement、proofName、submittedAt、decidedAt、reason |
| POST /admin/teacher-applications/{id}/decision | `{decision,reason}`，决策为 APPROVED 或 REJECTED，驳回须有理由。仅受理待审申请，成功后同步通知申请人 |
| GET /notifications、POST /notifications/{id}/read | 本人通知列表、标记单条已读，含 id、title、message、createdAt、readAt |
| GET /admin/accounts | q 按账号或显示名检索，返回账号及 disabled、lockedUntil、qualification |
| POST /admin/accounts/{id}/status、/reset-password | 分别传 `{disabled,reason}`、`{password,reason}`。原因 1～500 字。禁用、重置密码撤销目标旧会话，恢复不改变资格及临时锁定 |
| GET /admin/audit | start、end 为左闭右开时间，action 为动作代码。按时间倒序返回 id、actorId、actorName、action、target、createdAt、reason、before、after |
| GET、POST /courses | 本人班级列表或按 `{name,term,inviteExpiresAt?}` 建班。名称和学期各 1～120 字 |
| GET /courses/{id} | 本班资料含 id、name、term、role、teacherName、studentCount，教师另有 inviteCode、inviteExpiresAt |
| POST /courses/preview、/courses/join | 分别传 `{code}`、`{code,courseId}`，code 固定 6 位数字字符串。预览含 id、name、term、teacherName、joined。加入时重验令牌及课程，重复加入返回原班级 |
| POST /courses/{id}/invite | `{inviteExpiresAt?}`，日期须在未来，空值代表无期限。轮换后旧码立即失效 |
| GET /courses/{id}/members、POST /courses/{id}/assistants | 任课教师查看名单或提交 `{username,grant}`。名单含 accountId、username、displayName、role、joinedAt。撤销助教时恢复原有学生关系，未曾入班者移除关系 |
| GET、POST /courses/{id}/libraries | 本班库列表或 `{name}` 新建。库含 id、name、courseId、canManage。原件、上传与版本沿用资料接口，`POST /courses/{id}/search` 传 `{query}` |

## 事务调用

- `server.identity.require_account(db,learner_id)`、`require_admin` 在当前连接返回账号行，失败直接拒绝。每次使用 `session.learner(db)` 重验会话，跨模型调用和 SSE 发送前使用新快照。
- `server.courses.require_course(db,learner_id,scope_id,roles=(... ,))` 返回当前班级的 TEACHER、ASSISTANT 或 STUDENT。仅教师可管资料、邀请码、授权、作业和班级报告。助教仅有本班目录和题库维护权。
- `server.identity.audit(db,learner_id,action,target,now,reason=...,before=...,after=...)` 使用业务写事务。变更前后只传可公开给管理员的结构化摘要，禁止传口令、证明、邀请码、会话令牌和私人学习内容。记录长期保存，覆盖 90 天最低要求。
