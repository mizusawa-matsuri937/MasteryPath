# P4～P6 页面计时

在构建完成的仓库里运行。只用临时生成的合成账号、讲义和题图。工具不会访问日常数据库，不保存账号密码，不会自动开启外部模型。每次选择新的输出路径。需要本机 Chrome，支持环境变量 `MP_CHROME_PATH`。OCR 使用已安装的 Tesseract 与中文、英文语言数据。

~~~sh
.venv/bin/python -m tools.performance.learning --scenario tutor --smoke --out .local/check-tutor.json
.venv/bin/python -m tools.performance.learning --scenario coach --smoke --out .local/check-coach.json
.venv/bin/python -m tools.performance.learning --scenario map --smoke --out .local/check-map.json
.venv/bin/python -m tools.performance.learning --scenario ocr --out .local/p6.json
~~~

前 3 项是单条页面自检，注入[隔离替身](../../../tests/performance/learning/simulation.py)，明确不具备评定性能资格。OCR 执行 5 次预热及 20 次正式计时。要验证 P4、P5 的实际服务，须另行获得足够授权、完成[统一用量计数配置](../../../README.md)并将对应命令的 `--smoke` 替换为 `--deepseek`。计数限制和授权文件异常会阻止外发。不要重复使用结果文件。未获批准时只做离线自检。

- P4 在知识点发送按钮事件开始，记录当前轮回答正文首个可见有效字符，到完整文本且输入栏恢复的两段时间，含检索及等待。记录引用数量、检索方法与完整性。固定 20 问，每问加上长度和引用要求后不超过 100 字，正文超过 500 字记为失败。
- P5 教练从同一知识点每次新运行的第一步开始，点击至当前步可见，无人工等答。地图在同一条私人路径点击重新生成，计至首个模块名可见且可编辑，不保存草稿。两类各自统计。
- P6 在浏览器选择图片并准备后点击「识别题图」，计到新文字已回填且可编辑。题图由 [samples.py](samples.py) 生成，JPEG 与 PNG 各 10 张另加 5 张预热，均小于 2,000,000 字节。输出列出摘要、字节数和预期题干。仅覆盖合成英文印刷体，手写与真实照片另验。
- 正式 P4、P5 各轮之间至少间隔 7 秒。每组单账号、同一份资料，预热 5 次，正式 20 次。连续两次异常即保留原始失败并终止，样本不足不算通过。P95 使用最近秩，另列最大值、失败、超时、降级及缺失值。结果保留每条状态，失败或缺测不会按零秒计入。
- 本地回环 HTTP 只能给出开发机观测，还需按 V3.3 第 4、5 章单列正式硬件、全程 HTTPS、网络往返与上下行条件。达到单机样本限值不证明这些环境要求已满足。

故障场景见[集成测试](../../../tests/integration/test_m4_resilience.py)。原始题图和真实班级记录不进入计时。
