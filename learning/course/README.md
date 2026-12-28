# 课程题库、作业与答案权限

[身份与课程关系](../../server/identity/README.md)和[阶段契约](../../contracts/m3.md)定义会话、角色与时间。以下入口均位于 `/api/v1`，当前教师、助教或学生的资格取自服务端。一人在另一门课的身份不能授予本班权限。

## 编辑课程内容

- 任课教师和本课助教通过 `GET /courses/{course}/catalog` 读取修订号及章、节、点，以原 `revision` 提交 PUT。已练习点保留原主键。未截止作业使用的点不可停用，包括未来开课的作业。其他点停用时，撤销排期和结束教练与目录写入一并提交。
- 在相同路径加 `/preview`，POST 传入 `text` 或本班已生效课件的 `versionId`。解析中文章、节、点和常用数字标题，PDF 复用已确认的页面文字。只提供草稿，需维护者检查层级、名称和点类型，再保存。粘贴与课件草稿最多处理十万字符。
- `GET /courses/{course}/bank` 返回当前教师题版。POST 新增，`PUT /courses/{course}/bank/{cardVersion}` 修订并生成新标识。新作业只能选当前有效题版。已经发布的作业和旧作答始终保留发布时的题版与判分依据。
- `GET /courses/{course}/bank/template` 获取[题库模板](../../fixtures/m3/README.md)。同目录下 `POST /preview` 上传 `file`，支持不超过 5 MiB、1000 条数据的 xlsx，题目以文本录入。返回 `valid,errors,items,previewId`。有误时列出行号及原因，整批不入库。成功后以 `previewId` 提交 `POST /confirm`。同一维护者本课只保留最新成功预检，30 分钟内有效。确认时复核身份、课程、目录修订及判分依据。

## 发布作业与重新打开

| 调用 | 服务端行为 |
| --- | --- |
| `GET /courses/{course}/assignments` | 仅任课教师和学生可读。返回 `serverNow,items`，学生看到自己的答题数。 |
| `POST /courses/{course}/assignments` | 任课教师提交 `title,startsAt,deadline,cardVersions`，可指定 `hintMode`，默认开启。期限须晚于开始及当前时刻。服务器固定题版顺序，记录发布操作。 |
| `GET /assignments/{id}` | 返回当前状态、可提交和延期标志、题卡与变更历史。学生在开始前只能查看任务摘要。开始时转为 OPEN，最新截止时转为 CLOSED。 |
| `POST /assignments/{id}/extend` | 教师提交更晚的 `deadline`。旧期限、操作人、变更时刻、新期限及审计同事务保存。以服务器当前生效值复核，原答不变。 |
| `POST /assignments/{id}/attempts` | 本班学生提交 `cardVersion`。作答时段内返回 `{card,feedback}`，无保存记录时 feedback 为 null。并发打开同一题共用本轮标识，主动重练使用[统一作答接口](../../contracts/m2.md)。 |

截止后不得新交或重新签发原作业轮。对本人已到期且同源的复习任务，允许独立的 REVIEW 练习，保留原 `assignmentId` 与 `parentAttemptId`。这次练习只改变个人学习记录。作业详情始终按 ASSIGNMENT 读取，复习或同类题不增加作业交卷人数，也不覆盖作业作答。

## BR-13 的调用位置

所有时间参数 `now` 为服务端 UTC 毫秒整数。权限和内容须从同一数据库事务读取。需要等待外部服务时，在调用前和发回结果前分别复核。

- `server.assessment.get_attempt(db, learner_id, attempt_id, now)` 先查归属，再按实际题版读取卡片和反馈。其 `card` 中的 `scopeId,pointId,cardVersion,source,attemptId,assignmentId` 构成作业来源。输入一条作答标识就能从服务端恢复这些字段。禁止从同名知识点或题面猜测作业。
- `learning.course.policy.visibility(db, binding, now)` 由作答服务用持久化绑定调用。签发、首次保存、反馈丢失后的重发和历史回看分别核验。关闭提示时本轮须成功保存才开放解析，最新截止后按权回看。受限阶段仅显示本人输入、判分状态、获准方向及个人进度，不附标准答案、参考答案和解析。
- `policy.authorize(db, learner_id, scope_id, point_id, assignment_id, attempt_id, now)` 供导师与教练调用。传入的作答必须属于本人、本班、本点，且与指定作业一致。受限时仅按题型或通过校验的教师提示给出方向，不向模型发送题文。未带来源也检查同点受限作业。同题版的两份作业各自判断，已开放来源不能用来询问同点另一道仍受限的题。查看历史时用 `active=False`，仍检查归属、期限和权限。
- `policy.protected_text` 检查同班跨点直接复现的完整题干、答案、正确选项正文和解析。检索调用 `filter_materials`，定位和读取调用 `require_material`，只过滤含受限内容的课程资料版本。文本按完整原件检查，PDF 按已提取的页面文字及重叠段检查。受限时跨点自由问答先核对完整回复，再发送正文。正式授课仍需教师检查图片、OCR 漏字、语义改写及隐含答案。文本比对无法证明任意变述都无泄露，单字和公式也可能误拦。私人同名路径独立。

## M4 交接

[错题与跨端输入](../../fixtures/m4/learning-origin.json)沿用[两名学生作答样例](../../fixtures/m3/assessment.json)的简答题和时刻。样例内的错题、修订和同类题是下一阶段的合成输入。当前 M3 不接受未实现的错题绑定。Web 与小程序发回相同的 `attemptId,answer` 时，服务器应返回同一保存快照，并按最新权限决定是否附带解析。

1. 从问答转入时，先读取本人的 `tutor_questions` 和原题来源。错题确认稿与第 1 轮在同一事务保存，保留用户实际确认的题面、作答和错因。修订只追加历史，原作业标识独立于后续题版。
2. `bank.select_versions(db, learner_id, course_id, point_id, now=now, limit=3)` 返回 1～3 上限内的可用教师题版，可能为空。未截止作业涉及的题及后续修订暂不抽取。本次变式的题版与原作业可能不同，按已确认错题关联核对原始来源，不能拿变式题版替代原作业题版验权。轮次更新应使用[作答事务](../../server/assessment/README.md)传入的连接。
3. 学情统计先验本班任课权限，期末快照取最后一次有效判分，零分计入，未判分不计。错因按确认及修订时刻还原，提问按发问时刻归集。班级细项按不同学生去重，少于五人或可由差值还原的小样本不披露。复习完成率查历史轮次。

## 复验

以下命令离线复核目录、题库、作业与导师权限，使用模型输出替身及真实临时数据库。

~~~sh
.venv/bin/python -m pytest -q tests/learning/course tests/learning/test_restrictions.py tests/integration/test_courses.py
~~~

另行测试真实问答时，按[根目录说明](../../README.md)先完成授权、费用限制与私有配置。仅在获准后运行 `.venv/bin/python -m tests.learning.course.probe --deepseek`。该命令使用临时数据库、合成账号与讲义，向 DeepSeek 发送获准的合成问题和片段，检索使用内置词元向量。探针检查延期前后引用、原件和原答可见性，未通过授权检查时不启动。其他探针见[学习服务说明](../providers/README.md)。
