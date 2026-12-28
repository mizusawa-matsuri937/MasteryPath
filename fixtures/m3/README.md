# 课程题库合成样例

[Excel 模板](question-bank-template.xlsx) 包含三条合成练习，用于对照字段和验证导入。使用前在本班目录建立唯一启用的“进程调度”知识点，或用本班实际知识点标识替换第一列。共享到正式课程前由教师检查题干与判分依据。

保留“题库”工作表和首行的十列。每行一题，数据从第 2 行起。题型从下拉菜单选择。题干、选项、答案、解析和提示均使用纯文本，避免宏、公式与外链。

| 题型 | 选项 | 答案 |
| --- | --- | --- |
| 单选题 | 依次填写 A 至 D，至少两项。正文彼此不同，不要附带标签。 | 正确标签或唯一正确正文。 |
| 简答题 | 留空。 | 题干应明确规范写法。判分前去除首尾空白并合并连续空白。 |
| 开放题 | 留空。 | 可填参考答案。本题只记录作答。 |

解析说明判分依据。提示只写启发式方向，不能直接透露答案。首次校验通过后再确认写入。出错时依据提示的行号和原因修正整批内容后重提。

## 复现样例

应用安装、模板下载及导入直接使用已提交工作簿，无需运行生成器。若需重制合成样例，可在提供 Node.js 与 `@oai/artifact-tool` 的制表环境运行以下命令。第一个参数是输出目录中的文件名，第二个参数为可选的技术检查预览路径。脚本会重开工作簿并逐格对照输入。

~~~sh
mkdir -p .local/bank
node fixtures/m3/build-question-bank.mjs .local/bank/sample.xlsx .local/bank/sample.png
.venv/bin/python -m pytest -q tests/learning/tutor/test_map_and_template.py
~~~

模板无宏、外链或个人作者信息。导入身份和课程归属由服务端检查，工作簿不携带账号、班级或权限凭据。

## 服务端交接

[作业期限样例](learning-policy.json)使用同一版教师题、两份作业与一条私人同名路径。作业从周三 20 时延至周四 20 时。问答和教练只接受已核实归属的作答标识，客户端提供的作业标识不能改变已绑定来源。M2 未配置课程策略时，所有带未核实作业标识的请求返回 403。

- 现有 `learning.tutor.shared.authorize` 读取题卡真实来源，返回 `assignmentId` 与 `restricted`。课程接入将统一使用作答服务的同一策略，流式发送、恢复、重发与回看均须重查。
- `learning.tutor.records.sources_allowed` 核对原件、权限和生效版本。送入生成服务的全部片段与来自前轮的依赖均保存到 `tutor_answers.dependencies`。只会对已核验的引用编号创建 `tutor_citations` 条目。正式课程应把授权与作业限制应用到引用及独立原件读取。
- `tutor_questions` 保存 `learner_id,scope_id,point_id,topic,created_at`。课堂统计按授权范围、提问时刻和不同学生聚合，排除私人路径，不返回原问题和回答。错因属于经学生确认的错题及其修订历史，与题卡报错表 `learning_reports` 分开。
- M2 的 `POST /feedback/report` 绑定原回答或原作答的真实版本。只有本人私人路径的生成题可通过 `POST /feedback/reports/{id}/correct` 和 `POST /feedback/reports/{id}/review` 纠正并独立核验。管理员身份不授予通读私人学习记录的权限。
