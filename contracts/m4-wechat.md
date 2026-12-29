# M4 微信身份、扫码及提醒

沿用 [M3 身份与授权](m3.md)。所有 HTTP 入口以 `/api/v1` 开头，失败体为 `{code,message}`。客户端先以 `GET /session` 取得访客会话。Web 使用 `GET /auth/me` 恢复身份，小程序冷启动后重新登录。Web 自动携带同源 HttpOnly 会话，小程序在当前进程内保留 `mp_session`，所有小程序请求均附 `X-MP-Client: miniprogram`。开发工具的同站请求须来自与服务端应用标识匹配的官方来源，此标记不授予业务权限。普通业务请求均附 `X-MP-Learner` 比对当前身份。登录成功使用服务端新会话。换号后丢弃旧页面、待处理请求和草稿，不从查询串、扫码结果或客户端字段信任账号标识。

### 微信开发者工具连接远程服务

开发者工具访问远程 HTTPS 地址时可能发送 `Sec-Fetch-Site: cross-site`。仅在无 `Origin`、单一小程序标记、`Sec-Fetch-Mode: cors`、开发者工具 User-Agent 和精确的 `https://servicewechat.com/<当前应用标识>/devtools/page-frame.html` 来源同时满足时识别该请求。来源标记只用于识别请求场景，服务不开放浏览器跨域授权。客户端仍须独立建立会话、验证账号与课程权限。

## 入站

| 方法与路径 | 输入、成功响应和失败行为 |
| --- | --- |
| GET /wechat/status | `{loginAvailable,templateId,linked,subscribed,remaining}`，未配置时可使用账号密码，模板为空时仍能使用站内复习。 |
| POST /wechat/login | 未登录小程序提交 `{code}`。已绑定直接返回标准身份，未绑定返回 `{status:"CONFIRM_REQUIRED",ticket,expiresAt}`，不建档。 |
| POST /wechat/confirm | 原会话提交 `{ticket,displayName,confirm:true}`，两分钟内一次有效。建档、唯一绑定、审计、创建普通账号会话同事务，回传标准身份。 |
| POST /wechat/bind | 小程序先验证已有账号，再提交 `{code,confirm:true}`。原账号和微信身份在应用内均唯一。冲突 409 BINDING_CONFLICT，不覆盖绑定。 |
| POST /wechat/qr | 网页提交 `{purpose:"LOGIN"}` 或已登录账号提交 `{purpose:"BIND"}`。返回 `{challengeId,purpose,payload,expiresAt}`，两分钟有效。二维码内容为 `masterypath://wechat/{challengeId}`，由本小程序打开扫一扫。 |
| POST /wechat/qr/preview | 小程序提交 `{challengeId}`，核对 `{purpose,displayName,expiresAt}`。未登录网页不可创建绑定码，不能在原网页确认自己的登录码。 |
| POST /wechat/qr/confirm | 手机用户明确确认，提交 `{challengeId,code,confirm:true}`。网页登录须已在本人小程序中登录同一绑定的微信，返回 `{status:"APPROVED"}`。扫码绑定另返仅手机显示的六位字符串 `pairingCode`，不会立即落绑定关系。 |
| POST /wechat/qr/poll | 原网页提交 `{challengeId}`，未扫时返回 PENDING。登录确认后返回 `{status:"APPROVED",identity}` 并轮换会话。绑定确认后先返回 `{status:"CONFIRM_BINDING"}`，停止轮询，网页输入手机配对码后再次提交 `{challengeId,pairingCode}`。错误返回 422 PAIRING_MISMATCH，第五次错误返回 409 QR_CANCELLED 并作废本次请求。 |
| POST /wechat/qr/cancel | 仅原网页可提交 `{challengeId}`，成功 204。新二维码使原会话同类旧码失效，过期 410 QR_EXPIRED，取消 409 QR_CANCELLED。 |
| POST /wechat/subscription/challenge | 已关联小程序提供新 `{code}` 验证同一微信。取得 `{grantId,templateId,expiresAt}`，五分钟有效。 |
| POST /wechat/subscription | 用户主动点击后，以 `{enabled:true,grantId,result}` 记录本次微信弹窗结果。accept 增一次，reject、ban、filter 清除剩余次数。重复同一结果不增次数，不同结果冲突。本人在两端均可用 `{enabled:false}` 取消余量并作废尚未提交的授权。两种操作均返回当前状态。 |

扫码时若对端退出，返回 409 QR_CANCELLED 并保留本端会话。登录批准后若账号禁用，不允许在网页建立会话。关键写入失败返回 503 STORAGE_UNAVAILABLE，同一事务内的关联、审计或次数变更均回滚。

所有 `code` 来自一次新的 `wx.login`。客户端不传 OpenID、平台会话密钥、内部账号标识或目标用户编号。换证网络调用与数据库写事务分离。换证前后分别重查会话、账号状态和目标归属。凭据、短码与配对码不得进入日志或截图。账户被禁用、临时锁定、绑定冲突或微信服务不可用时，请按接口提示处理，仍保留账号密码登录入口。

## 出站与重放

提醒复用授权后的站内清单。每日按北京时间、账号唯一预占，发送前查当天有效授权和当前到期知识点去重数量。正式模板只传计数信息，跳转 `pages/reviews/index` 后重新请求 `GET /reviews`。不从消息内容还原排期。

| 状态 | 含义 |
| --- | --- |
| UNAUTHORIZED | 本地尚无可用授权，或微信拒绝订阅。后者记为已尝试，不能再发当天的消息。 |
| PRECHECK_FAILED | 取得发送凭证前失败，未扣授权，可在同日恢复服务后再次执行。 |
| IN_FLIGHT | 已扣一次授权并预占当日发送资格。调用中止后不自动重发。 |
| SENT | 发送接口明确受理。不表示手机已读或系统通知已显示。 |
| FAILED | 发送失败、超时或未能确认结果。同日不盲目重试。 |

服务端只接受内部已核实的响应。重复回执或未知投递标识不影响其他数据。没有允许移动端指定接收人、发送内容或确认送达的入口。详见[部署与核查](../server/wechat/README.md)。

## 课程与学习

课程访问和题卡判分继续使用 [M2 学习接口](m2.md)、[M3 课堂接口](m3.md)。重复提交使用原始 `attemptId` 和完全相同的答案。换答案须独立重练。作业延期后，答题、来源、历史、教练和错题重新按原绑定验权。同名私人知识点独立。跨端[展示样例](../fixtures/m4/web.json)、[身份与摘要回执](../fixtures/m4/identity.json)、[题卡与错题来源](../fixtures/m4/learning-origin.json)均为离线合成数据。
