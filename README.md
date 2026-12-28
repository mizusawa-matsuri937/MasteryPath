# MasteryPath · 掌握式学习系统

学习者以知识点为单位组织资料、提问和练习。每次有效判分后，系统更新个人进度并安排复习。学习者可随时查看到期任务。教师可以布置作业，通过班级汇总了解共性难点。

**当前从 M1 开始**　[领取任务](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready) · [全部 Issues](https://github.com/mizusawa-matsuri937/MasteryPath/issues) · [里程碑](https://github.com/mizusawa-matsuri937/MasteryPath/milestones) · [工作包与验收](docs/tasks.md)

## 三人如何开工

| 分工 | 主要方向 | M1 首个任务 | 由谁复核 |
| --- | --- | --- | --- |
| [part1](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=is%3Aissue%20label%3Apart1) | 学习空间、Web 与小程序 | [#1 路径、地图与资料界面](https://github.com/mizusawa-matsuri937/MasteryPath/issues/1) | part2 |
| [part2](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=is%3Aissue%20label%3Apart2) | 核心业务、持久化与运行环境 | [#2 个人空间服务与存储](https://github.com/mizusawa-matsuri937/MasteryPath/issues/2) | part3 |
| [part3](https://github.com/mizusawa-matsuri937/MasteryPath/issues?q=is%3Aissue%20label%3Apart3) | 资料、智能学习与教学内容 | [#3 资料解析与授权检索](https://github.com/mizusawa-matsuri937/MasteryPath/issues/3) | part1 |

从对应 Issue 认领，按 [M1 接口约定](contracts/m1.md) 使用同一批合成样例。三项任务可同时开始。开发分支与 PR 规则见[领取与复核](docs/tasks.md#领取与复核)，集成时由 part2 组织一次真实的创建、上传和重启回查。

~~~sh
git clone https://github.com/mizusawa-matsuri937/MasteryPath.git
cd MasteryPath
python3 tools/check.py
python3 tools/make_handouts.py
~~~

使用 Python 3.9 或以上版本即可检查开工材料并生成试验讲义。这两条命令只检查仓库和构造测试输入，应用启动命令由 M1 各模块实现后提供。

## 两次产品迭代，五个交付阶段

| 阶段 | 目标 | 按 part1、part2、part3 排列 | 联调牵头 |
| --- | --- | --- | --- |
| [M1](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/1) | 个人学习空间与资料基础 | [#1](https://github.com/mizusawa-matsuri937/MasteryPath/issues/1) · [#2](https://github.com/mizusawa-matsuri937/MasteryPath/issues/2) · [#3](https://github.com/mizusawa-matsuri937/MasteryPath/issues/3) | part2 |
| [M2](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/2) | 导师、教练与个人复习 | [#4](https://github.com/mizusawa-matsuri937/MasteryPath/issues/4) · [#5](https://github.com/mizusawa-matsuri937/MasteryPath/issues/5) · [#6](https://github.com/mizusawa-matsuri937/MasteryPath/issues/6) | part1 |
| [M3](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/3) | 账号、课程与作业权限 | [#7](https://github.com/mizusawa-matsuri937/MasteryPath/issues/7) · [#8](https://github.com/mizusawa-matsuri937/MasteryPath/issues/8) · [#9](https://github.com/mizusawa-matsuri937/MasteryPath/issues/9) | part3 |
| [M4](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/4) | 错题强化、学情报告与微信小程序 | [#10](https://github.com/mizusawa-matsuri937/MasteryPath/issues/10) · [#11](https://github.com/mizusawa-matsuri937/MasteryPath/issues/11) · [#12](https://github.com/mizusawa-matsuri937/MasteryPath/issues/12) | part2 |
| [M5](https://github.com/mizusawa-matsuri937/MasteryPath/milestone/5) | 系统验证、部署复现与三人答辩 | [#13](https://github.com/mizusawa-matsuri937/MasteryPath/issues/13) · [#14](https://github.com/mizusawa-matsuri937/MasteryPath/issues/14) · [#15](https://github.com/mizusawa-matsuri937/MasteryPath/issues/15) | part1 |

M1～M2 完成个人学习，M3～M4 增加课程协作、错题与微信端，M5 在同一版本上验证并准备交付。各阶段从前一阶段的真实验收与交接记录取得输入。

## 开发手册

| 文件 | 适用场景 |
| --- | --- |
| [spec.md](docs/spec.md) | 查 V3.3 的 21 个用例、业务规则、10 组验收场景和 P1～P6 指标 |
| [design.md](docs/design.md) | 确认接口由谁提供、谁接入，数据由谁保存 |
| [tasks.md](docs/tasks.md) | 查 15 项工作包、独立测试、集成检查及下一阶段输入 |
| [decisions.md](docs/decisions.md) | 记录各 Issue 的取舍、交接与复核依据 |
| [evidence](evidence/README.md) | 提交可复现的测试记录与阶段结论 |
