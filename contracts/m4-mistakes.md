# M4 · 本人课程错题与同类题

所有路径带 `/api/v1` 前缀。Web 和小程序共用同一份存储、[作答接口](m2.md)和[课程权限](m3.md)。仅本班 STUDENT 在有效会话中操作自己的错题。时间为带时区的 ISO 字符串。字符串标识最长 128 个字符，仅接受字母、数字、连字符和下划线。

## 新建和校对

| 方法与路径 | 请求与响应 |
| --- | --- |
| `GET /mistakes/source` | 查询参数 `scopeId` 与 `questionId` 或 `attemptId`。返回 `scopeId,pointId,stem,answer,restricted` 及可用的 `questionId,attemptId,assignmentId`。导师问题只带入本人原问，若无本人作答则 answer 为空。直接选择题卡时须已交卷。 |
| `POST /mistakes/ocr` | 用户确认后上传 multipart 的 `scopeId,file`。JPEG 或 PNG 静态图，不超过 2,000,000 字节及 1600 万像素。收到并保存原图后返回 `imageId,text,code,notice`。识别成功为 OK，失败或超时也返回 200 和原图标识，text 为空且附手输提示。 |
| `GET /mistakes/images/{imageId}` | 仅上传人仍是本班学生时可看该图片。返回原图二进制，禁止缓存。已删除的错题图不可读取。 |
| `POST /mistakes/suggest` | 校对后提交 `scopeId,stem,answer`，可传 `pointId,questionId,attemptId`。返回 `pointId,cause,notice`，无推荐的字段为 null。模型失败、题文敏感、作业受限或目录变更时允许手选。推荐不会创建错题。 |
| `POST /mistakes` | 发送本人确认稿，成功返回 201 和详情。确认稿、修订 1 和练习第 1 轮同事务保存。 |
| `GET /mistakes` | 可按 `scopeId,pointId,cause` 组合筛选，未归类传 `cause=NONE`。不指定课程时只列本人仍有学生权限的班级。返回 `{items:[...]}`，按修改时间倒序。 |
| `GET /mistakes/{mistakeId}` | 返回本人确认稿、修订历史和最近 30 次关联练习。重访不再调用 OCR 和推荐。 |
| `PUT /mistakes/{mistakeId}` | 提交 `revision,pointId,stem,answer,cause`。成功返回新详情，保留原问题、题卡、图片、作业和初次确认时间。旧版本冲突时重新加载后由本人核对。 |
| `DELETE /mistakes/{mistakeId}` | 204，撤销练习并从本人错题本移除。保留历史作答、错因统计所需修订与个人复习排期。 |

确认稿的手输例子如下。选择原问题或已答题卡时另带 `questionId` 或 `attemptId`。填写的分类点须在本班且启用。照片上传成功后另带 `imageId`。不要回传 `assignmentId`、题源或学习者编号。

~~~json
{
  "scopeId": "course-a",
  "pointId": "point-a",
  "stem": "先到先服务的英文缩写是什么？",
  "answer": "RR",
  "cause": "概念不清",
  "clientId": "confirm-demo-1"
}
~~~

题干和本人作答各 1 至 4000 字符，不能全为空白。错因可暂不归类，传 null 或在首次确认时省略。已归类的值限于“概念不清”“公式记错”“计算失误”“审题不清”“方法不会”。建议在首次确认前分配 `clientId`，网络重试沿用该标识。同一人的同标识、同确认稿返回现有详情，内容不一致返回 409 CONFIRM_CONFLICT。

## 详情与练习

列表中的错题包含 `mistakeId,scopeId,scopeName,pointId,pointName,stem,answer,cause,source,round,understoodCount,revision,confirmedAt,updatedAt,restricted,canPractice`。来源为 MANUAL、PHOTO、QUESTION 或 ATTEMPT，附可用的 `questionId,attemptId,assignmentId,imageId`。详情另有两组记录。

- `history` 按修订号倒序，含 `revision,pointId,pointName,stem,answer,cause,changedAt`。教师报告只按已授权的统计口径回查，不返回本人题干、图片或答案。
- `attempts` 按签发时间倒序，每项为 `{card,feedback}`。未交时 feedback 为 null。当前已无权读取的题卡不返回。

用 `POST /mistakes/{mistakeId}/similar` 发送 `{"count":2}`。允许 1～3，省略 count 默认 1。成功为 201，返回 `{items:Card[],notice?}`。先从本班可用教师题中选择，不够才对可用的知识点尝试生成和独立复算。无题时 items 为空，notice 提示回看资料。生成题须展示“AI 生成，仅供参考”。

新题 `card.source` 为 SIMILAR，`origin` 为 TEACHER 或 AI，关联 `mistakeId`，有原作业时保留 `assignmentId`。作答只提交 `attemptId,answer`。答对使累计“会了”次数和当前轮次各加 1，答错只把轮次重置为 1。开放题和同答重发不改变轮次。收到反馈后重取错题详情，避免在客户端重复累加。题目报错沿用 `/feedback/report`，按 `canCorrect` 是否为真决定能否提交修订。

受限时只显示学生自行录入的内容和获准的结果、方向。不得用题版、题干相同或当前所在点推断授权。更正分类后，原练习仍按签发点和原作业重新验权。原作业截止后不能新开作业轮，独立同类题和真实到期复习不改原作答。

## 错误与恢复

- OCR_TIMEOUT、OCR_FAILED、OCR_NOT_REVIEWED、OCR_UNAVAILABLE 均保留已收到的图片。客户端从确认上传起满 5 秒转手动输入，迟到结果不能覆盖人工稿。网络中断未取得 imageId 时保留本机图片和文字，可重传或移除照片改为手输。
- 413 IMAGE_TOO_LARGE、422 INVALID_IMAGE 需先换图或压缩。409 IMAGE_USED、REVISION_CONFLICT、POINT_CHANGED、POINT_INACTIVE、MISTAKE_DELETED 需核对当前错题与目录。
- 401 或 403 表示会话、范围或内容权限不足，须清除受影响的旧内容。保存事务失败返回 503，保留原始输入和标识重试。

[合成来源样例](../fixtures/m4/learning-origin.json)与[课程题库规则](../learning/course/README.md)可用于逐字段核对。从 M3 升级后需运行迁移 011，旧作答仍按原学习者和题版归属。
