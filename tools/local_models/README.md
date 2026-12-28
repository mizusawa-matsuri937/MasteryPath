# 在 Apple Silicon 上运行本地模型

此工具与应用分开启动。Apple Silicon 的 macOS 开发机可在不配置云端密钥的情况下运行两项真实推理服务。下载步骤访问公开发布地址，推理步骤只监听本机回环地址。准备合成、已去标识的材料，避免输入个人数据。

## 获取与校验

同一目录需包含 `bootstrap.sh`、`verify.sh`、`service.sh`、`run_lab.py`、`probe.py` 和 `probe_embed.py`。使用 Apple Silicon 原生终端，需 Python 3.11 或 3.12 和 macOS 自带的 curl、tar、shasum。首次联网下载约 2.56 GB，建议至少预留 3 GB 本地磁盘。

```sh
cd tools/local_models
chmod +x bootstrap.sh verify.sh service.sh
./bootstrap.sh
./verify.sh
```

已有完整权重时，上述脚本只校验并复用模型。下载被中止可再次执行 `./bootstrap.sh`，错误文件保留在本目录下的 .local/，校验异常时先隔离错误的 .part 或目标文件再下载。若仅运行已经准备好的本地目录，无需联网。

| 组件 | 固定版本 | 许可与来源 |
| --- | --- | --- |
| llama.cpp | b13743，macOS arm64 | [ggml-org 发行版](https://github.com/ggml-org/llama.cpp/releases/tag/b13743)，MIT |
| 中文指令模型 | Qwen3-4B-Instruct-2507，Unsloth GGUF Q4_K_M | [原始模型](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) 与 [量化模型](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9)，Apache-2.0 |
| 中文向量模型 | bge-small-zh-v1.5，CompendiumLabs GGUF F16 | [原始模型](https://huggingface.co/BAAI/bge-small-zh-v1.5) 与 [转换模型](https://huggingface.co/CompendiumLabs/bge-small-zh-v1.5-gguf/tree/5bf683e6a1bd454bbb60ba051088c50731d63fcb)，MIT |

归档与权重的字节数、SHA-256 和固定来源见 bootstrap.sh。完整下载量为 2,563,094,213 字节。权重、运行库、缓存和日志均不放入公开仓库。共享给其他开发者时只需分发上述脚本和说明，由各自按源站许可获取依赖。

## 启动与停止

```sh
python3 run_lab.py --probe
python3 run_lab.py
```

第一条同时启动两个服务并实测兼容接口，探测结束自动关闭这两个进程。第二条同时启动两个服务，出现 Ready 后可开启应用。按 Ctrl+C 同时停止。端口已占用时脚本会退出，不会替换其他实例。

Apple Metal 在隔离环境中可能不可访问。可用 `python3 run_lab.py --cpu` 仅通过 CPU 运行，实际计时需分开记录。若要逐个服务测试故障降级，可在两个终端分别执行 `./service.sh embed` 和 `./service.sh chat`，单独停止任意一个终端的进程后重放相应流程。`./service.sh chat-cpu` 使用四个 CPU 线程。

## 后端连接

| 功能 | Base URL | 模型别名 | HTTP 接口 |
| --- | --- | --- | --- |
| 对话与生成 | `http://127.0.0.1:18088/v1` | `qwen3-4b-instruct-2507` | `POST /v1/chat/completions` |
| 资料索引与查询 | `http://127.0.0.1:18089/v1` | `bge-small-zh-v1.5` | `POST /v1/embeddings` |

两个接口均为免密钥的本机测试入口。仅让同机后端使用，避免对外暴露端口或经过代理。检查可用性可请求各自的 `GET /v1/models`。如业务服务运行在容器中，其回环地址默认指向容器本身。当前本地方案采用同机进程。

对话上下文为 16,384 token，1 个并发槽，未开启思考模式。向量为 512 维，CLS 池化，L2 归一化，每条最多 512 token，4 个并发槽。800 字中文片段可只在编码时拆分成不超过 400 字的小段，求平均后归一化，并保留原始片段、页码与定位。切换向量模型须对对应版本重建索引或在检索时按模型隔离。

## 检查口径

在已启动服务旁运行 `python3 probe_embed.py` 或 `python3 probe.py`，在 .local/ 写入 probe-embed-results.json 和 probe-results.json。前者核对维度、归一化、顺序、相关性和并发。后者检查中文普通回答、带引用的 SSE 回答以及受约束的知识地图 JSON。每项都使用合成题材，样本量仅用于验证接入。输出中的耗时是本机进程间请求耗时，仍须另测应用端到端性能与教师审定样本。
