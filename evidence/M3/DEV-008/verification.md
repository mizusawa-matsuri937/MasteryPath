# DEV-008 · 账号、课程成员、系统配置与审计

2026-12-28，关联 [#8](https://github.com/mizusawa-matsuri937/MasteryPath/issues/8)。part2 开发 Agent 负责 UC-12A～E、UC-13A～B、T-AUTH、T-CLASS，配置专项 Agent 交付 007、配置服务与独立测试。part3 轮换复核，另有数据专项和集成复查。本记录不替代 M3 同一候选的整体验收。

## 版本、环境与结果

macOS 26.5.1 arm64，Python 3.12.14，SQLite 3.53.4，FastAPI 0.169.1，pytest 9.2.0，uv 0.11.25，Node.js 24.22.0，Chrome 159。临时库只含合成班级、随机账号和合成证明。部署初始化由实际 CLI 经标准输入完成，无默认口令。

| 范围 | 受测基线 | 实际结果 |
| --- | --- | --- |
| 工作包 | 从 `b55a717` 开发到 `050d801`，含配置专项 `fe2155e` 和 `5b57e4f` | `make check`、全量 Ruff、`git diff --check` 均为 0。`.venv/bin/python -m pytest -q --tb=short tests/server` 151 项通过 |
| 工作包单独运行全仓 | `050d801`，未叠加 DEV-009 | 322 项通过，12 项失败。旧版导师夹具手工加载 001、002、004，未加载系统配置表，真实新索引读取配置时返回缺表异常。保留缺表拒绝行为，未删除或跳过失败测试 |
| 完整装配 | 集成基础 `64b5e35`、服务端 `050d801`、学习组件 `5cef13b` | DEV-009 的导师夹具改用完整迁移，原 12 项及全部测试均通过。Ruff 退出 0，pytest 441 项通过。part3 另以 `c6c4cbb` 的学习组件与本包复跑 441 项通过 |
| Web 交叉验收 | 上一行真实服务搭配 DEV-007 `7a338d1` | 94 项 Vitest、构建与六项教学 Chrome 实测通过。禁用与锁定、配置冲突、审批补交、双标签认领、按班授权、资料撤权、提示作业及截止切换均从真实接口读写。桌面与窄屏截图已查看 |

### 复现完整装配

在仓库根目录执行。各工作包保留独立开发历史，以下只导出对应版本的责任目录。浏览器演练仅使用临时库和受控时钟。

~~~sh
candidate=$(mktemp -d)
git archive 64b5e35 | tar -xf - -C "$candidate"
git archive 050d801 server tests/server fixtures/m4 | tar -xf - -C "$candidate"
git archive 5cef13b learning tests/learning fixtures/m3 | tar -xf - -C "$candidate"
git archive 7a338d1 web fixtures/m3 fixtures/m4 | tar -xf - -C "$candidate"
cd "$candidate"
uv sync --frozen --python 3.12
.venv/bin/python -m ruff check server learning contracts tests deploy tools
.venv/bin/python -m pytest -q --tb=short
npm --prefix web ci
npm --prefix web run build
npm --prefix web test
.venv/bin/python tools/make_handouts.py
printf '%s\n' '2026-12-30T19:50:00+08:00' > .local/clock.txt
MP_REMOTE_ENABLED=0 MP_LLM_BASE_URL='' MP_EMBED_BASE_URL='' .venv/bin/python -m tests.server.clocked_app --port 15175 --clock-file .local/clock.txt --database .local/m3-web.sqlite3
~~~

在同一临时目录另开终端运行 `MP_E2E_URL=http://127.0.0.1:15175 npm --prefix web run test:e2e:teaching`，结束后停止测试服务。该入口不部署至生产。部署管理员的[创建命令和权限矩阵](../../../server/identity/README.md)与[配置说明](../../../server/settings/README.md)另列。

## 业务核对和独立复查

- [登录与旧空间](../../../tests/server/test_identity.py)核对相同密码的不同随机盐、含首尾空白的密码、五次错误与 15 分钟精确边界。旧空间需要有效访客凭据、账号登录和明确确认。认领成功后轮换会话，旧学习者标识和完整数据保留。目标已有内容时两边独立。跨标签旧身份请求返回 409。
- 集成复查发现已撤销会话可能仍携带认领资格，已在 `c3fe90a` 清除并重验。数据专项发现两台设备各有非空访客空间时，首台确认会使另一份待认领凭据失效。`9f7f90d` 在第二台登录前拒绝并保留原会话，`32e6ce0` 补回归。另一个仍有效的原访客会话可以重新申请，未核实来源保持隔离。
- [审核与管理](../../../tests/server/test_governance.py)覆盖无效证明、越权读取、重复申请、驳回补交和通知。四次并发审批恰好一次成功，其余返回 409。模拟通知中止和审计静默未写入，业务一并回滚，申请保持待审。禁用、重置、恢复均独立于资格和未到期锁定。禁用超过 15 分钟后仍拒绝登录。按时间范围查询审计，测试时钟推进 91 天后原记录仍在。未声称真实经过 91 天。
- [课程关系](../../../tests/server/test_courses.py)核验前导零、旧码失效、过期边界、错误班级、双班不同角色、临时助教与原学生身份恢复。10 路并发加入只增加一位学生和一条有效历史。审计失败不留成员。授课教师不能将本班资料挂入私人路径，助教可读但不能维护，撤权后原件、片段、检索与目录均拒绝。
- 受限作业按当前身份、来源与最新期限核验。数据专项指出旧的跨点 AI 卡可能重复题面或判据，DEV-009 增加判据检查，本包拒绝受限读取并过滤列表。原作业截止后禁止新答或重练。本人已到期的复习可签发新一轮，保留原作业和父标识，历史成绩不覆盖。独立检索与已核定作业的导师问答分开检查，避免因另一份同题作业误拦授权回答。
- [参数与生效](../../../tests/server/settings/)覆盖七项设置、新失败周期、新教练运行、下一次有效判分、新索引、双管理员并发和故障回滚。配置专项 Agent 另在临时库与本机服务验证获准 Qwen 型号切换、BGE 分段、重启和审计，未调用收费外部服务。
- [平台接入](../../../tests/server/test_platform.py)仅验证已完成平台凭证核对后的内部账号边界。非法昵称统一返回 422，未确认不建档，锁定和禁用不签发会话。M4 实现平台换证、真实设备和投递。当前提供[合成回执](../../../fixtures/m4/identity.json)及[四人与五人历史](../../../fixtures/m4/report-history.json)，由[回算测试](../../../tests/server/test_m4_handoff.py)确认零分、未判分、人数去重、期末快照和按轮次结清，不代表真实班级或微信消息。
