# 学习服务接入

无需模型即可使用本地文本解析、词元向量和关键词检索。语义向量与对话是两个独立配置。先启动相应服务，再在运行后端的同一个终端设置下列环境变量。

~~~sh
export MP_LLM_BASE_URL=http://127.0.0.1:18088/v1
export MP_LLM_MODEL=qwen3-4b-instruct-2507
export MP_EMBED_BASE_URL=http://127.0.0.1:18089/v1
export MP_EMBED_MODEL=bge-small-zh-v1.5
~~~

## 调用边界

- `learning.providers.chat.Chat.from_env()` 的 `complete(messages, as_json=True)` 请求返回 JSON 对象文本，调用方须给出 JSON 结构并核验业务字段。`stream(messages)` 仅迭代正文，断流、空回答与被截断的内容都会报告失败。对话地址追加 `/chat/completions`。DeepSeek 可使用 `https://api.deepseek.com` 和已开通的模型名，在该域下默认关闭思考输出。
- `MP_EMBED_BASE_URL` 后追加 `/embeddings`，请求含 model 和 input 数组。默认片段 800 字符，相邻重叠 80。仅编码时按每段 400 字符进一步拆分，向量依分段长度加权后归一化，页码和原文片段不变。编码模型改变时，旧索引与新向量不混算，命中旧词项时降级关键词。需要按新模型建索引时重新上传替换，保留旧引用。模型名应当唯一标识模型版本。
- 关键词用 SQLite FTS5。中文词元含单字和相邻双字，其他语言按词切分。默认本地向量是 512 维词频特征哈希，只反映词汇相似性。配置语义模型后，小范围按余弦比较，大范围结合关键词与投影桶筛选候选。纯语义候选需要达到 `MP_EMBED_MIN_SCORE`（默认 0.58，范围 0～1）。真实课程宜用获授权样本校准。
- `MP_OCR_PROVIDER=tesseract`（默认）在本机运行 Tesseract，`MP_OCR_LANG` 默认 `chi_sim+eng`。设置为 `http` 时，`MP_OCR_URL` 必须是完整端点。请求 JSON 的 image 字段是移除元数据的 PNG 的 Base64，响应 JSON 的 text 字段为识别文字。只由应用在用户确认扫描件识别后调用。

## 凭据与隐私

回环服务免密钥。其他端点须同时满足 HTTPS、明确设置 `MP_REMOTE_ENABLED=1` 及对应服务密钥。凭据变量为 `MP_LLM_API_KEY`、`MP_EMBED_API_KEY`、`MP_OCR_API_KEY`。仅通过服务端运行环境注入。不要将密钥写进命令历史、版本库、前端或测试报告。客户端关闭重定向及环境代理。

只处理获授权、已去标识的样本。自动规则可拦截常见姓名标签、账号、联系方式与凭据，不能识别全部自然语言中的隐私。资料在切分前须通过整篇和跨页检查，否则阻止云端向量化，保留正文供本地补建。外部模型使用引用前应同时检查授权、当前版本与 `remoteSafe`。云端图片只接收已人工检查无个人信息的输入，`MP_OCR_APPROVED_IMAGES` 指向仅保存在本机的文本文件，每行一个经审核图像的 SHA-256 十六进制摘要。扫描 PDF 对应实际渲染送识别的逐页 PNG，不能以 PDF 的摘要代替。缺少清单或不匹配时阻止发送，可改用本地识别。

## 复跑

在仓库根目录执行 `.venv/bin/python -m tests.learning.probe`。可叠加 `--bge`、`--qwen`、`--tesseract`，分别要求上述固定回环地址已有相应服务、或已安装指定语言包。输入均由仓库生成。命令不读取云端密钥。
