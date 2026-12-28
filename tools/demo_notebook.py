"""Create the teaching demo through normal authenticated routes. No provider requests."""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook

from tools.classroom import TEMPLATE, get, preview_bank, request

POINT = "进程状态转换"
EXERCISES = (
    ("进程获得处理器后，由就绪转入哪种状态？用两个汉字回答。", "运行", "分到处理器后开始执行。"),
    ("进程等待磁盘读取完成时处于哪种状态？用两个汉字回答。", "阻塞", "磁盘读取属于要等待的外部事件。"),
    (
        "磁盘读取已结束，进程仍未分到处理器，应转为哪种状态？用两个汉字回答。",
        "就绪",
        "所需事件已完成，等待处理器分配。",
    ),
)


def additional_bank(teacher, course):
    # Keep the public template unchanged and preview the same file that will be confirmed.
    workbook = load_workbook(TEMPLATE)
    sheet = workbook.active
    sheet.delete_rows(2, sheet.max_row - 1)
    for stem, answer, why in EXERCISES:
        sheet.append(
            [POINT, "简答题", stem, None, None, None, None, answer, why, "先判断进程还缺少哪种资源。"]
        )
    data = BytesIO()
    workbook.save(data)
    workbook.close()
    sample = preview_bank(teacher, course, data.getvalue())
    if not sample["valid"] or len(sample["items"]) != len(EXERCISES):
        raise RuntimeError("演练题库预检失败。")
    request(
        teacher, "POST", f"/courses/{course}/bank/confirm", 201, json={"previewId": sample["previewId"]}
    )


def seed(group, timeline, present):
    course = group.scope
    additional_bank(group.teacher, course)
    tree = get(group.teacher, f"/courses/{course}/catalog")
    point = next(
        p["id"]
        for chapter in tree["chapters"]
        for section in chapter["sections"]
        for p in section["points"]
        if p["name"] == POINT
    )
    timeline.time = present - timedelta(hours=30)
    for i, student in enumerate(group.students):
        draft = {
            "scopeId": course,
            "pointId": point,
            "stem": "时间片用完后，如果进程仍有工作要做，会回到哪个队列？",
            "answer": "等待队列",
            "cause": "概念不清" if i else "审题不清",
        }
        row = request(student, "POST", "/mistakes", 201, json=draft)
        item = "/mistakes/" + row["mistakeId"]
        if not i:
            request(
                student,
                "PUT",
                item,
                json={
                    "revision": row["revision"],
                    "pointId": point,
                    "stem": draft["stem"],
                    "answer": draft["answer"],
                    "cause": "概念不清",
                },
            )
        card = request(student, "POST", item + "/similar", 201, json={"count": 1})["items"][0]
        if card["origin"] != "TEACHER":
            raise RuntimeError("演练必须优先使用教师原题。")
        key = next(answer for stem, answer, _ in EXERCISES if stem == card["stem"])
        wrong = "运行" if key != "运行" else "阻塞"
        request(
            student,
            "POST",
            "/attempts/submit",
            json={"attemptId": card["attemptId"], "answer": key if i in (2, 4, 5) else wrong},
        )
    # Repeat with a new attempt after the first due date. Only learner 01 advances.
    timeline.time = present - timedelta(hours=19)
    student = group.students[0]
    mistake = get(student, "/mistakes?scopeId=" + course)["items"][0]
    item = "/mistakes/" + mistake["mistakeId"]
    card = request(student, "POST", item + "/similar", 201, json={"count": 1})["items"][0]
    key = next(answer for stem, answer, _ in EXERCISES if stem == card["stem"])
    request(student, "POST", "/attempts/submit", json={"attemptId": card["attemptId"], "answer": key})
    updated = get(student, item)
    if updated["round"] != 2 or updated["understoodCount"] != 1 or len(updated["history"]) < 2:
        raise RuntimeError("演练的错题轮次或修订记录不完整。")
