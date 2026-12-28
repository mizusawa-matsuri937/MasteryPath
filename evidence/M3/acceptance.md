# M3 集成验收 · 账号、教学班与作业

2026-12-28 受测候选 `9975861df72c41eaa0b62d6d6e050c3213e26fcb`，基线为 M2 主线 `b55a717`。按[阶段标准](../../docs/tasks.md#m3)放行 M4。合成业务数据，开发、复核和主集成均由 Agent 执行，不代表教师签字。原始日志、账号和过程截图仅留在本机受控工作区。公开截图见各包记录。

| 任务与分支评审 | 验收依据 | 非原作者复核 |
| --- | --- | --- |
| [#7 · PR 27](https://github.com/mizusawa-matsuri937/MasteryPath/pull/27) | [DEV-007](DEV-007/verification.md) | part2 轮换复核与独立体验审查 |
| [#8 · PR 26](https://github.com/mizusawa-matsuri937/MasteryPath/pull/26) | [DEV-008](DEV-008/verification.md) | part3 轮换复核与独立数据审查 |
| [#9 · PR 25](https://github.com/mizusawa-matsuri937/MasteryPath/pull/25) | [DEV-009](DEV-009/verification.md) | part1 轮换复核与独立权限、架构审查 |

## 同一候选复验

在 macOS 26.5.1 arm64，Python 3.12.14、SQLite 3.53.4、Node 24.22.0、npm 11.19.1、Chrome 159 上，以 Git 导出树及独立数据库执行。Python 依赖按锁文件同步，前端复用上一候选由 npm ci 安装且清单与锁逐字节相同的依赖。正式复现可在完整仓库先执行 `make setup`。[Ubuntu CI](https://github.com/mizusawa-matsuri937/MasteryPath/actions/runs/52268583339) 在独立安装、迁移、回归与浏览器演练后通过。

| 命令与环境 | 实测结果 |
| --- | --- |
| `make build`、两次 `make migrate`、`make test` | 均退出 0，Python 505 项、Web 94 项通过，含跨端样例、事务、权限和无网络替身测试。 |
| `.venv/bin/python tools/smoke_space.py`、`.venv/bin/python -m tests.learning.probe --tesseract` | 退出 0。三次服务启动，双用户隔离，PDF、TXT、MD 原件与历史页通过。真实 Tesseract 成功，内置向量不可用时在同一授权范围回退关键词。 |
| `.venv/bin/python tools/smoke_upgrade.py --repository <完整仓库路径>` | 退出 0。从实际 M2 版本写入旧库，迁移后保留零分、排期与旧引用。先注册者未取得访客空间，明示认领后重发仍是原作答。 |
| `.venv/bin/python tools/check_browser.py --rehearsal --screenshots` 对应的本机分组 | 16 个样例、4 个常规实服、1 个固定时钟、6 个教学场景全部通过。最初组合另带可选在线组，恢复离线预算限制后该组在启动前被拒，组合命令退出 1，未将该组计入通过。随后单独运行同一脚本的 check_rehearsal，四角色 87 个本地业务请求通过，退出 0。 |
| 事先授权的 `.venv/bin/python -m tests.learning.course.probe --deepseek` 与 `.venv/bin/python tools/smoke_learning.py --deepseek` | 两项退出 0。真实 DeepSeek 默认型号可用。课程讲义回答附 1 条引用，延期后的原截止只显示方向且 0 引用，新截止恢复答案和 1 条引用。个人讲义换版后定位从第 8 页变为第 10 页。4 模块草稿、开放题、教练出题和待答恢复、同答重发、在线备份与断开模型后还原均通过。仅为功能样本，不代表 P4/P5 或教师确认。 |

## 关键场景与修复

- **T-AUTH、T-CLASS**　两班教师、助教、多名学生分别检查拒绝与补交、审核、邀请码重置、撤权、退班、禁用叠加锁定、跨班访问及无权原文关闭。管理员无权直接查看个人答案。修复平台认证成功后未清零连续错密次数，数据审查在修正后复核 9 组独立脚本和 169 项测试。旧导师夹具缺设置表曾造成 12 项失败，已统一加载完整迁移，实际缺表时仍拒绝访问。
- **T-HW、T-REF**　目录及题库导入先预演，错行整批撤销。有效作业知识点禁止停用。学生共享目录，各自进度与排期独立。周三 19:50 延至周四 20:00，原截止重验题卡、重发、教练、问答、引用与资料。延期失败保留原期限，截止后只读。另检查提示关闭、同题不同作业和私人同名点。修复跨点旧题复现受限解析、过期引用和阈值下调影响旧作答。未保证自动识别所有语义改写或图像内答案。
- **独立复核**　修复手机发送键被遮挡、切题草稿丢失、进度与班级人数显示。旧 384 维合成索引切至内置 512 维后回退关键词，历史原文仍可按版本核验。早期本机推理验收因服务停止出现降级，切换 API 后以本候选复验。修复启动器丢弃显式计数路径、继承旧端点的问题，架构审查 193 项离线回归通过。另以四进程同时竞争 13 个模拟名额，48 次尝试仅 13 次到达替身。各专项与主测试重叠，不累加。

## 交接

part1 承接[小程序和重发入口](../../fixtures/m4/web.json)，part2 提供[身份与回执](../../fixtures/m4/identity.json)和[报告历史](../../fixtures/m4/report-history.json)，part3 提供[错题及来源](../../fixtures/m4/learning-origin.json)。[样例契约](../../tests/integration/test_cross_device_contract.py)已核对学习者、作答标识、输入及权限。真实微信换证、订阅、真机相机与投递尚未验证，由 M4 区分开发工具、平台实测和本地替身。默认验证无需外部生成服务。
