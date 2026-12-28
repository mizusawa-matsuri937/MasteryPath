# DEV-003 · 资料解析、版本索引及授权检索

2026-12-28。part3 开发 Agent 实施，part1 开发 Agent 独立复核。对应 [#3](https://github.com/mizusawa-matsuri937/MasteryPath/issues/3)、UC-07、UC-08、BR-08、T-REF。基线 `20a496e`，本工作包代码与样例受测提交 `f3ead36`。

## 独立验证

macOS arm64、Python 3.11.15、SQLite 3.53.1（FTS5、JSON）、pypdfium2 5.16.1、Pillow 13.0.0、NumPy 2.4.6、httpx 0.29.0、pytest 9.2.0。

~~~sh
uv sync --frozen --python 3.11
python3 tools/make_handouts.py
make check
.venv/bin/python -m ruff check learning tests/learning contracts/materials.py
.venv/bin/python -m pytest -q tests/learning
.venv/bin/python -m tests.learning.probe --tesseract
~~~

命令均退出 0。73 项测试通过。独测真实运行 SQLite、FTS5、PDFium 和本地词元向量。上游文档及版本表为测试夹具，模型响应断流、超时和网络拒绝使用注入的编码器、OCR 或 HTTP 模拟传输。测试未读取个人资料或调用付费服务。

| 检查 | 实测 |
| --- | --- |
| 提取 | TXT、Markdown、带 BOM 的 UTF-16 按段定位。PDF 逐页定位，混合扫描页需确认。损坏、加密、空白、无效切分及 OCR 超时均有明确状态。 |
| 位置与版本 | 800 字符切分、80 字符重叠，末段保留。第 8 页旧引用在替换后仍可定位，新查只命中第 10 页。未授权同名文件不返回，原件缺失、过期候选、伪造编号与错位引用被拒绝。 |
| 索引 | 向量故障时保留待建正文和生效版。重新建索引沿用原片段及隐私标记，不再识别扫描页。重启、VACUUM、级联删除、回滚和 FTS5 重建均保留预期范围。 |
| 查询 | 验证单字、双字、4 段、4,000 字符及超限情况。慢编码器用缩短的 30 ms 查询预算验证及时回退，生产上限 2 秒。故障恢复关键词时沿用获准版本；无命中返回空列表，检索本身失败返回 RETRIEVAL_UNAVAILABLE。 |
| 交换 | 校验 SSE 完成标记、中断、空结构、向量维度和顺序。模拟 DeepSeek 请求验证只发送角色、脱敏正文和必要参数。未获授权的云端 OCR 图像未发出。 |

## 本机真实推理

本机启动 llama.cpp b13743、BGE-small-zh-v1.5 F16 与 Qwen3-4B-Instruct-2507 Q4_K_M，安装 Tesseract 5.5.2 和 chi_sim+eng 后执行以下命令，退出 0。

~~~sh
.venv/bin/python -m tests.learning.probe --bge --qwen --tesseract
~~~

- 三份合成 PDF 共 26 页。每次入库后查 scheduler 依次命中第 8、10、10 页，耗时 5.6、6.2、5.0 ms。三次 volcano 均空，旧引用仍在第 8 页。
- Qwen JSON 数值样例通过，176.7 ms。一次流式问答首个有效字符 77.0 ms，28 个字符接收完毕为 293.1 ms。
- 一张合成扫描页先返回需要确认，确认后正确提取 Scheduler，识别路径用时 171.5 ms。

以上为功能探针的单机观察值，不能替代 P3～P6 全量计时或教师确认的答案质量评测。DeepSeek 线上调用、云端 OCR 和真实课程数据尚未验证。

## 跨模块预联调

使用主集成分支 `01f36f8` 与本工作包 `f3ead36` 组装独立测试目录，Python 3.12.14，按该集成分支的锁文件重装。

~~~sh
dest=$(mktemp -d)
git archive 01f36f8 | tar -x -C "$dest"
git archive f3ead36 learning tests/learning contracts/materials.py fixtures/m2/learning.json | tar -x -C "$dest"
cd "$dest"
uv sync --frozen --python 3.12
.venv/bin/python -m pytest -q tests/server tests/learning tests/integration
.venv/bin/python tools/smoke_space.py
~~~

各命令退出 0。35 项服务端、73 项学习模块、5 项跨模块测试合计 113 项通过。三次进程启动验证会话、地图、原件持久化和双用户隔离。受控断开向量服务时同范围关键词可用，恢复补建后新旧页码正确，外键检查通过。单独复核 DEV-002 后再次实测跨重启补建仅调用 1 次真实 Tesseract，另一个会话返回 403，较晚结束的旧候选返回 409。阶段放行另由集成候选决定。

## 修复与交接

- 独立数据审查发现分段可能割裂身份标签和内容。改为切分前检查整份正文与跨页拼接，入库标记 remote_safe。默认重叠、零重叠、自定义重叠及跨页负例均未发送未脱敏片段。
- part1 复核发现微信 ID、短 QQ 号与分隔书写的身份标签漏检，另有单段超过总预算而漏查的反例。补充了 10 种身份标识回归，段长范围定为 1～4,000。part1 于 `f3ead36` 独立重跑 73 项及四类身份负例、超长段设置，确认通过。
- [提供方配置](../../../learning/providers/README.md)说明服务参数和未授权时的行为。[M2 合成输入](../../../fixtures/m2/learning.json)提供地图、导师、教练与检索失败样例。[契约](../../../contracts/m1.md)与 [Python 边界](../../../contracts/materials.py)规定调用方在同一写事务核对候选版本并切换状态。M2 使用 `verify_markers` 关联本次命中，使用 `resolve_reference` 核实固定版本、片段与位置，调用方仍须核实当前会话、作业限制及授权范围。
