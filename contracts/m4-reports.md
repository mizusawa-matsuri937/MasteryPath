# M4 · 个人学情与班级报告

版本 0.5。UC-11A、UC-11B 通过 `/api/v1` 访问，要求账号已登录。沿用 [M3 会话与班级角色](m3.md)。Web 个人入口为 `#/reports`，教师入口为 `#/reports/{courseId}`。访客不能读取报告。

## 使用方式

先取目录，从中选择有权访问的范围，再查询报告。日期为北京时间自然日，`start` 和 `end` 均含当天，格式为 `YYYY-MM-DD`，按日期从早到晚排列。最早为 1970-01-01，最晚为服务端今日。查询今日截止到服务器当前毫秒，尚未到期的复习不进入分母。时间区间在库内按 UTC 毫秒左闭右开处理。

| 方法与路径 | 参数与结果 |
| --- | --- |
| GET /reports/scopes | 返回 `{items:[{id,name,kind,role}],today}`。个人路径为 PATH/OWNER，学生和教师课程为 COURSE/STUDENT、COURSE/TEACHER |
| GET /reports/personal | 查询参数 `scopeId,start,end`，仅能读取本人路径或本人作为学生的课程 |
| GET /reports/classroom | 同样的查询参数，仅任课教师。管理员、其他班教师和本班助教均无额外权限 |
| GET /reports/personal.pdf | 同个人查询参数。返回 application/pdf 附件，要求每次重新鉴权，空报告允许导出。班级报告没有导出个人明细的入口 |
| POST /reports/personal/advice | JSON 请求体只接收 `scopeId,start,end`。返回 `{status,text}` |
| POST /reports/classroom/advice | 与个人建议同形，输入仅限已获准披露的班级汇总 |

不接受 `learnerId`、原文或客户端计算的统计值。错误体沿用 [M1](m1.md)。未登录返回 401，越权返回 403，身份变更或生成时报告变更返回 409，非法日期返回 422。客户端收到失权提示立即丢弃旧内容。建议与 PDF 在响应前复查权限和原时间窗统计。建议可用时状态为 READY，服务不可用或响应无效为 UNAVAILABLE，没有获准的统计为 EMPTY，后两者的 text 为 null，不清除已有报告。

## 个人报告

范围字段 `scope` 与目录项一致。掌握度与复习完成率为 0～1 的比值，前端和 PDF 用百分比展示，最多保留两位小数。示例取合成数据。

~~~json
{
  "scope": {"id":"alpha","name":"操作系统 · 示例教学班","kind":"COURSE","role":"STUDENT"},
  "start":"2026-12-24","end":"2026-12-30","status":"READY",
  "points":[{"pointId":"p1","name":"进程调度","mastery":0.8,"mastered":true}],
  "causes":[{"name":"审题不清","count":2}],
  "reviews":{"completed":1,"due":2,"rate":0.5},
  "streakDays":3,"gradedCount":4
}
~~~

- `points` 按目录顺序，取期末前每点最后一条有效判分，时间相同时按落库序号判定。有效零分保留，开放题不产生分数。掌握状态按当时阈值判断，期间未重新作答也保留已有快照。
- `gradedCount` 是期内有效作答数。`streakDays` 从期末当天向前逐日回溯，每日至少一次有效判分，遇到中断结束。可超过本期长度。
- `causes` 只计期内确认的错题，按期末前最新修订归类。删除不改历史。未确认不计入，无分类的已确认条目归入“未归类”。
- `reviews` 按期内首次实际到期的不同轮次计算，取其中在期末前有完成作答的轮次。到期后改到未来不抹掉到期事实。无到期时 `due=0,completed=0,rate=null`。详见[复习历史](../server/assessment/README.md)。
- 未产生可展示统计时 `status=EMPTY`，页面显示“暂无数据”。

## 班级报告

~~~json
{
  "scope":{"id":"alpha","name":"操作系统 · 示例教学班","kind":"COURSE","role":"TEACHER"},
  "start":"2026-12-24","end":"2026-12-30","status":"READY","minimum":5,
  "points":[{"pointId":"p1","name":"进程调度","mastery":0.4}],
  "causes":[],"topics":[{"name":"其他提问主题（合并）","count":5}],
  "hidden":{"points":false,"causes":true,"topics":false}
}
~~~

先复核当前任课权限，再从成员历史恢复期末学生范围；当前任课人不会因历史任教而绕过撤权。仅取本课数据。每名学生每点只计最后一次有效分数，缺测排除。错因取确认期内的期末修订，提问用服务器在提问时保存的课程知识点主题。每项按不同学生计人数，按人数降序排列。

少于 5 人贡献的细项先合并同类项，再按人去重。低样本知识点只合并同一小节及同一类型，每人先求本人在合并组中的均值。合并行的 `pointId` 仅作展示键。其余低样本按错因或提问主题分别尝试合并。合并后仍不足、或能由同类分组差额反推出不足 5 人的项目不返回。无任何总分、名单、提问正文、个人答案、私有路径或隐藏项人数。各项均为空时用 EMPTY 区分无数据，用 HIDDEN 区分全部受保护。部分隐藏则保留 READY 和相应的 hidden 标记。

[内部计算与导出](../server/reports/README.md) · [统计基准](../fixtures/m4/report-history.json) · [错题历史与来源](../fixtures/m4/learning-origin.json)
