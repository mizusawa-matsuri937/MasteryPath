# 学习服务接入

按[项目启动与授权说明](../../README.md)在自己的终端配置 DeepSeek。只在服务端使用凭据。实际调用 API 前先确认合成样本和费用上限。离线模式保留资料解析、检索、教师题、手动自测与复习。无需下载推理权重。

## 对话与隐私

- 服务端使用 HTTPS 访问 DeepSeek。每次生成前从已授权的配置读取型号。`Chat.from_env().complete(messages, as_json=True)` 要求返回 JSON 对象，调用方还需提供结构示例并核验业务字段。`stream(messages)` 仅迭代回答正文，断流、空回答和截断都会报告失败。
- 仅发送获准且已去标识的内容。姓名、账号、联系方式与凭据等自动筛查不能涵盖全部自然语言隐私。资料在分段之前做整篇与跨页检查。使用引用前复核权限、当前版本及 `remoteSafe`，受限作业只显示安全方向。不要把密钥写入命令历史、版本库、前端或报告。
- 探针使用[根目录说明](../../README.md)中的 `tools.deepseek.configure_probe()`。显式选择 `--deepseek` 后才加载该入口，要求事先授权及已初始化的用量记录，默认位置为 `.local/evaluation.sqlite3`，可用 `MP_EVAL_LEDGER` 指向指定记录。校验失败即退出。未选择该参数时，不读取真实对话凭据或调用 DeepSeek。

## 检索与扫描件

- 内置编码器用词频特征哈希生成 512 维向量，测量词汇相似性。中文词元含单字和相邻双字，其他语言按词切分。SQLite FTS5 提供关键词检索。默认每段 800 字符，相邻重叠 80。向量不可用、超时或与历史索引编码不兼容时，在原有权限范围内改用关键词，保留原始定位。需要更新旧索引时可上传新版本，历史引用仍核验旧版。
- 识别扫描件需用户确认。默认使用系统已装的 Tesseract，`MP_OCR_LANG` 默认 `chi_sim+eng`。合成扫描页探针只使用这一入口。未安装或识别失败时可保留原件并按提示处理。
- 独立部署如启用已授权的 HTTP OCR，使用 `MP_OCR_PROVIDER=http`、`MP_OCR_URL` 完整端点及服务端 `MP_OCR_API_KEY`，外部请求还须允许远程服务并采用 HTTPS。只接受经人工确认去标识的图像，`MP_OCR_APPROVED_IMAGES` 指向本机审批清单，逐行记录清除元数据后的 PNG 的 SHA-256 摘要。扫描 PDF 须逐页核对实际渲染图，缺少清单或摘要不符即阻止发送。请求的 JSON 字段 `image` 是 PNG 的 Base64，响应字段 `text` 为识别文字。

## 复验

从仓库根目录完成依赖安装后，先运行离线验证。第三条命令仅在系统已具备 Tesseract 和对应语言包时执行。

~~~sh
.venv/bin/python -m tests.learning.probe
.venv/bin/python -m tests.learning.tutor.probe_correction
.venv/bin/python -m tests.learning.probe --tesseract
~~~

第一项检查合成讲义换版、向量命中、无关查询及旧版回查。第二项使用测试替身独立复算，复验权限、题目停推、冲突、服务故障、修订和新题交卷。离线测试结果不代表真实模型质量。

以下每条命令都会请求计费服务。仅在获准后按验证目标单独执行，勿默认批量运行。所有探针使用合成数据，检索始终使用内置词元向量。人工仍须对照证据复核回答的语义和题意。

| 验收内容 | 显式命令 |
| --- | --- |
| JSON、SSE 与资料定位 | `.venv/bin/python -m tests.learning.probe --deepseek` |
| 地图草稿、资料问答和三类题卡 | `.venv/bin/python -m tests.learning.tutor.probe --deepseek` |
| 合成讲义与反例核对 | `.venv/bin/python -m tests.learning.tutor.probe_grounding --deepseek` |
| 报错与独立求解 | `.venv/bin/python -m tests.learning.tutor.probe_correction --deepseek` |
| 教练出题、重启恢复和同答重发 | `.venv/bin/python -m tests.learning.test_coach_flow --deepseek` |
| 课程延期与引用权限 | `.venv/bin/python -m tests.learning.course.probe --deepseek` |
