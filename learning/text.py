"""可复现的中英混排词元，同时用于中文短词、关键词索引和本地向量。"""

import re
import unicodedata
from collections import Counter

_TOKENS = re.compile(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", re.UNICODE)
_STOP = frozenset(
    [
        "什么",
        "为什么",
        "怎么",
        "如何",
        "请问",
        "可以",
        "的是",
        "有什么",
        "是否",
        "请解释",
        "请说明",
        "the",
        "and",
        "or",
        "what",
        "is",
        "in",
        "of",
        "a",
        "to",
    ]
)


def tokens(text: str, *, document: bool = False) -> list[str]:
    result = []
    for part in _TOKENS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if "\u3400" <= part[0] <= "\u9fff":
            # 一字检索可回查。长问句用相邻双字，避免“的”等单字淹没主题。
            if document or len(part) == 1:
                result.extend(part)
            result.extend(part[i : i + 2] for i in range(len(part) - 1))
        else:
            result.append(part[:96])
    return result


def terms(text: str) -> list[str]:
    words = tokens(text)
    filtered = [t for t in words if t not in _STOP]
    unique = list(dict.fromkeys(filtered or words))
    # 每个词元均由白名单正则生成；SQL 仍用绑定参数。
    if len(unique) > 48:
        unique = unique[:24] + unique[-24:]
    return unique


def counts(text: str) -> Counter[str]:
    return Counter(tokens(text))
