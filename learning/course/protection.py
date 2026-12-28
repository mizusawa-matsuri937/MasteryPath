"""受限作业只显示受控的解题方向。跨知识点和资料检查复用相同的题面与答案集合。"""

import json
import re
import unicodedata
from collections.abc import Iterable
from sqlite3 import Connection, Row

# 单条、简短、方向性语句才沿用教师提示，其他情形由题型提供安全的操作建议。
_DIRECTION = re.compile(
    r"(?:按|先|请先|试着|不妨|根据)[\u4e00-\u9fff]{1,30}(?:思考|判断|比较|分析|检查|推断|推导|验证)[。]?"
)
_HINTS = {
    "SINGLE": "逐项核对题干的限制条件，排除不满足条件的选项，再检查剩余选项。",
    "SHORT": "先列出已知条件，明确所求概念或计算目标，再检查术语和单位。",
    "OPEN": "先说明你的判断，再列出支持理由和可能的反例，最后检查适用条件。",
}
_CUES = re.compile(r"答案|解答|正确|排除|选项|结论|故选|应选|参考|解法|结果|就是|等于|可得|解析")


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _compact(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)


def _answers(version: Row) -> list[str]:
    answer = version["correct_answer"]
    if not answer:
        return []
    if version["kind"] == "SINGLE":
        for item in json.loads(version["options"]):
            if answer in (item["label"], item["text"]):
                return [item["label"], item["text"]]
    return [answer]


def _contains(normalized: str, compact: str, value: str) -> bool:
    needle = _compact(_normalize(value))
    if not needle:  # 算符本身也可能是简答。
        return bool(value.strip()) and _normalize(value.strip()) in normalized
    if len(needle) == 1:
        # 单个标签不能按子串匹配，否则字母 B 会匹配整份无关的 database 讲义。
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", normalized))
    return needle in compact


def matches(text: str, cards: Iterable[Row]) -> bool:
    """识别原题、正确选项文本与标签、标准或参考答案、解析。适用于已提取的可见文字。"""
    normalized = _normalize(text)
    compact = _compact(normalized)
    for row in cards:
        if any(
            _contains(normalized, compact, value)
            for value in (row["stem"], row["explanation"], *_answers(row))
            if value
        ):
            return True
    return False


def safe_hint(version: Row) -> str:
    direction = version["direction"]
    normalized = _normalize(direction or "")
    compact = _compact(normalized)
    if (
        version["origin"] == "TEACHER"
        and direction
        and _DIRECTION.fullmatch(direction)
        and not _CUES.search(direction)
        and not matches(direction, (version,))
        and not any(
            _contains(normalized, compact, item["text"]) for item in json.loads(version["options"])
        )
    ):
        return direction
    return _HINTS[version["kind"]]


def overlap(left: str, right: str) -> int:
    # 历史索引可能使用不同的重叠长度，不能假定当前配置或固定为 80。
    if not left or not right:
        return 0
    start = max(0, len(left) - len(right) + 1)
    while (start := left.find(right[0], start)) != -1:
        if right.startswith(left[start:]):
            return len(left) - start
        start += 1
    return 0


def version_contains(db: Connection, version: str, locked: list[Row]) -> bool:
    # 文本直接检查原件，避免答案跨片段、分散在空白或重叠区域。PDF 沿提取页序重组。
    row = db.execute(
        """SELECT v.name,v.status,CASE WHEN lower(v.name) NOT LIKE '%.pdf' THEN o.content END AS content
           FROM document_versions v
           JOIN version_originals o ON o.version_id=v.id WHERE v.id=?""",
        (version,),
    ).fetchone()
    if not row or row["status"] not in ("READY", "ARCHIVED"):
        return True
    if not row["name"].lower().endswith(".pdf"):
        raw = row["content"]
        try:
            text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
        except UnicodeDecodeError:
            return True
        return matches(text, locked)
    parts, merged = [], []
    previous = page = None
    for chunk, number in db.execute(
        "SELECT text,page FROM chunks WHERE version_id=? ORDER BY ordinal", (version,)
    ):
        shared = overlap(previous, chunk) if previous and number == page else 0
        parts.append(chunk)
        merged.append(chunk[shared:])
        previous, page = chunk, number
    return not parts or matches("".join(parts), locked) or matches("".join(merged), locked)
