"""合成探针共用入口。先解析显式授权，再按需加载 DeepSeek 的用量和配置检查。"""

import argparse
import os


def options(*, requires_chat: bool = False, tesseract: bool = False) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument(
        "--deepseek",
        action="store_true",
        required=requires_chat,
        help="仅在已获授权并设置用量限制时请求 DeepSeek，使用合成样本，可能计费",
    )
    if tesseract:
        parser.add_argument(
            "--tesseract", action="store_true", help="另测已安装的 Tesseract chi_sim+eng"
        )
    args = parser.parse_args()
    if args.deepseek:
        # 无授权或预算不足时在建立测试应用、上传样本之前终止。
        from tools.deepseek import configure_probe

        configure_probe()
    else:
        # 离线子进程不沿用父环境的对话服务，也不需要读取接口凭据。
        os.environ.update(MP_REMOTE_ENABLED="0", MP_LLM_BASE_URL="", MP_LLM_MODEL="", MP_LLM_API_KEY="")
    # 所有探针统一用内置词元向量。打开对话服务也不改变检索和 OCR 的网络边界。
    os.environ.update(MP_EMBED_BASE_URL="", MP_EMBED_MODEL="", MP_OCR_PROVIDER="tesseract")
    return args
