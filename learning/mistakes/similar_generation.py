"""UC-15 的逐题独立复核。生成、复算使用独立消息，均不持有数据库事务。"""

from collections.abc import Callable
from unicodedata import normalize

from learning.providers.chat import Chat
from learning.providers.remote import ProviderError, safe_for_chunk_export
from learning.tutor import cards

# 同一缺额最多两轮。换考查角度，不将上一题或其初答作为下一次输入。
_OBJECTIVES = (
    "用新情境考查基本概念的辨认。",
    "用一个实际案例考查适用条件。",
    "考查容易混淆的两个概念。",
    "改变一项条件，推断结果。",
    "考查流程中的下一步选择。",
    "从常见误解出发，辨析正确说法。",
)


def wording(text: str) -> str:
    """忽略全半角、空白及末尾标点，保留影响题意的运算符。"""
    return "".join(normalize("NFKC", text).split()).rstrip("。?！!")


def verified(
    chat: Chat,
    point_name: str,
    missing: int,
    used: set[str],
    allowed: Callable[[dict | None], bool],
) -> list[dict]:
    """服务故障或缺额复核仍冲突时，整批退回教师题，不签发半成品。"""
    accepted = []
    seen = set(used)
    for index in range(missing):
        for retry in range(2):
            if not allowed(None):
                return []
            context = "请拟一道独立的新题，不要在题干或选项中标记答案。" + _OBJECTIVES[2 * index + retry]
            try:
                draft = cards.generate(chat, point_name, "SINGLE", context)
                key = wording(draft["stem"])
                if not key or key in seen or not safe_for_chunk_export([cards.content(draft)]):
                    continue
                if not allowed(draft):
                    return []
                # independent_answer 构造第二份无历史消息，只传知识点、类型、题干和选项。
                solved = cards.independent_answer(chat, point_name, draft)
            except ProviderError as exc:
                if exc.code in {"INVALID_CARD", "INVALID_RESPONSE", "REVIEW_CONFLICT"}:
                    continue
                return []
            except TimeoutError:
                return []
            if cards.matches(draft, solved):
                accepted.append(draft)
                seen.add(key)
                break
        else:
            return []
    return accepted
