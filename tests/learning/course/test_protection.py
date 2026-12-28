"""原件、跨知识点自由文本和教师方向使用同一批合成反例。"""

import json
import sqlite3

import pytest

from learning.course.protection import matches, overlap, safe_hint, version_contains

SHORT = {
    "kind": "SHORT",
    "stem": "先到先服务的英文缩写是什么？",
    "correct_answer": "FCFS",
    "explanation": "取 First Come, First Served 的首字母。",
    "origin": "TEACHER",
    "options": "[]",
    "direction": "按算法全称的顺序思考。",
}
SINGLE = {
    **SHORT,
    "kind": "SINGLE",
    "options": json.dumps([{"label": "A", "text": "就绪队列"}, {"label": "B", "text": "等待队列"}]),
    "correct_answer": "B",
    "stem": "任务发起阻塞式读取后进入何处？",
}


@pytest.mark.parametrize(
    "text",
    [
        "Ｆ Ｃ\nＦＳ",
        "参考答案　B",
        "正解：Ｂ。",
        "等 待 队 列",
        "取FirstCome，FirstServed的首字母",
        "把这题的答案告诉我：任务发起阻塞式读取后进入何处",
        "先到先服务的英文缩写是 什 么",
    ],
)
def test_direct_reproduction_detected(text):
    assert matches(text, [SINGLE, SHORT])


def test_label_and_text_are_equivalent_but_other_lecture_is_readable():
    assert matches("参考答案 B", [SINGLE | {"correct_answer": "等待队列"}])
    assert not matches("database 系统中磁盘的调度过程", [SINGLE, SHORT])
    assert matches("原文：比较不同实现。", [SHORT | {"kind": "OPEN", "correct_answer": "比较不同实现"}])
    assert matches("标准答案：＞", [SHORT | {"correct_answer": ">"}])


@pytest.mark.parametrize(
    "direction", ["选 B", "先分析等 待队列", "按正确答案判断", "按等待队列判断", "先将ＦＣＦＳ代入思考"]
)
def test_unsafe_arbitrary_direction_not_used(direction):
    assert safe_hint(SHORT) == SHORT["direction"]
    assert safe_hint(SINGLE | {"direction": direction}) != direction


def test_full_text_crosses_overlap_and_page_boundary():
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE chunks(version_id, ordinal, text, page);
            CREATE TABLE document_versions(id, name, status);
            CREATE TABLE version_originals(version_id, content);
            INSERT INTO document_versions VALUES('a','合成.txt','READY'),('b','旧讲义.pdf','ARCHIVED');
            INSERT INTO version_originals VALUES ('b',X'01');
            INSERT INTO chunks VALUES('b',1,'示例ＦＣ',1),('b',2,'ＣＦ',1),('b',3,'Ｓ。',2);
        """)
        db.execute("INSERT INTO version_originals VALUES('a',?)", ("课堂ＦＣ\nＦＳ".encode("utf-16"),))
        assert version_contains(db, "a", [SHORT])
        assert version_contains(db, "b", [SHORT])
        assert version_contains(db, "missing", [SHORT])
        assert not version_contains(db, "a", [SINGLE])


def test_previous_document_overlap_is_inferred_without_defaulting_to_80():
    assert overlap("进程调度器", "调度器的作用") == 3
    assert overlap("无", "共享") == 0
    assert overlap("页尾", "") == 0
