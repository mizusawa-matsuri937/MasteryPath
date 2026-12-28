"""只发送已公开的汇总。数值由统计层提供，建议不能写回任何学习记录。"""

import json
import re
from collections.abc import Callable

from learning.providers.remote import ProviderError, deidentify
from server import settings
from server.context import ApiError, Session

from .windows import Window

_CATEGORIES = {"概念不清", "公式记错", "计算失误", "审题不清", "方法不会", "未归类", "其他错因（合并）"}
_UNSUPPORTED = re.compile(
    r"[^\u3400-\u9fff\s，。！？、；：‘’“”（）《》「」]"
    r"|[零〇一二三四五六七八九十百千万亿两半壹贰叁肆伍陆柒捌玖拾佰仟萬億]"
    r"|(?:掌握度|完成率|比例|正确率|出勤率|人数|错题数|得分|作答量|连续学习天数)(?:仅|只|已|均|约|高|低|达|为|是|不足|超过|不及|低于|高于)"
    r"|大多数|绝大部分|少数人|全部正确|均已|全员"
    r"|百分之|千分之|全班|所有人|无人|全对|全错|已达标|未达标|全部掌握|没有掌握"
)


def payload(report: dict, *, classroom: bool) -> dict:
    summary = {
        "掌握度（从低到高）": sorted(p["mastery"] for p in report["points"]),
        "错因分布": [
            [row["name"], row["count"]] for row in report["causes"] if row["name"] in _CATEGORIES
        ],
    }
    if classroom:
        summary["不同学生的提问人数（按主题排序）"] = [row["count"] for row in report["topics"]]
    else:
        summary["已判分作答数"] = report["gradedCount"]
        summary["连续学习天数"] = report["streakDays"]
        summary["复习完成轮数"] = report["reviews"]["completed"]
        summary["复习到期轮数"] = report["reviews"]["due"]
    return summary


def _request(chat, summary: dict, classroom: bool) -> str:
    audience = "任课教师" if classroom else "学习者"
    prompt = (
        f"你为{audience}提供具体可行的学习或教学行动建议。只依据本次汇总，用简短中文说明做法。"
        "不复述数值、统计结论、题目、答案或任何身份，不添加数字、姓名、网址、排名、分数或达标判断。"
        "禁止猜测没有列出的数据。只输出一个 JSON 对象，只有 text 一个键，值为建议正文。"
    )
    raw = chat.complete(
        [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(summary, ensure_ascii=False)},
        ],
        timeout=15,
        max_tokens=360,
        as_json=True,
    )
    answer = json.loads(raw)
    if not isinstance(answer, dict) or set(answer) != {"text"} or not isinstance(answer["text"], str):
        raise ValueError
    text = answer["text"].strip()
    # 去掉常见的非数量性固定词，其余中文数字、比例或成绩结论均不在文字建议中展示。
    words = re.sub(
        r"逐一|进一步|一一核对|统一|一致|一并|一起|唯一|单一|一步步", "", "".join(text.split())
    )
    if not 5 <= len(text) <= 260 or _UNSUPPORTED.search(words) or deidentify(text) != text:
        raise ValueError
    return text


def advise(session: Session, scope: str, span: Window, compute: Callable, *, classroom: bool) -> dict:
    with session.transaction() as (db, learner):
        original = compute(db, learner, scope, span)
        if original["status"] != "READY":
            return {"status": "EMPTY", "text": None}
        summary = payload(original, classroom=classroom)
        client = settings.chat(db)
    try:
        text = _request(client, summary, classroom)
    except (ProviderError, ValueError, TypeError, TimeoutError):
        text = None
    # 外部请求不持有数据库事务。重新按同一时间窗核对身份与可披露统计，拒绝迟到的越权结果。
    with session.transaction() as (db, learner):
        if compute(db, learner, scope, span) != original:
            raise ApiError(409, "REPORT_CHANGED", "报告内容已变化，请重新查询。")
    return {"status": "READY" if text else "UNAVAILABLE", "text": text}
