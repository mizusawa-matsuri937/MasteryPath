"""只替换 Chat.complete。拟题、题卡结构验证、独立求解输入及答案比较走正式实现。"""

import json

import pytest

from learning.mistakes.similar_generation import verified, wording
from learning.providers.remote import ProviderError


def draft(stem="先来先服务会先选哪个任务？", **changes):
    return {
        "kind": "SINGLE",
        "stem": stem,
        "options": [
            {"label": "A", "text": "先就绪的任务"},
            {"label": "B", "text": "运行时间最短的任务"},
        ],
        "correctAnswer": "A",
        "explanation": "解析哨兵：就绪的先后顺序决定执行次序。",
        "direction": "方向哨兵：思考入队顺序。",
    } | changes


class Script:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def complete(self, messages, *, as_json, timeout, max_tokens):
        assert as_json and timeout > 0 and max_tokens > 0
        assert [m["role"] for m in messages] == ["system", "user"]
        payload = json.loads(messages[-1]["content"])
        assert "解析哨兵" not in str(messages) and "方向哨兵" not in str(messages)
        if "选项" in payload:
            assert set(payload) == {"知识点", "题型", "题干", "选项"}
        else:
            assert set(payload) == {"知识点", "参考内容"}
        self.calls.append(payload)
        value = self.outputs.pop(0)
        if callable(value):
            value = value()
        if isinstance(value, Exception):
            raise value
        return json.dumps(value, ensure_ascii=False)


def approve(candidate):
    return True


def test_per_gap_retry_only_after_conflict_and_separate_solver_input():
    data = [draft(f"独立场景 {i} 怎么选？") for i in range(6)]
    sequence = []
    for i, candidate in enumerate(data):
        sequence.extend([candidate, {"answer": "B" if i % 2 == 0 else "先就绪的任务"}])
    model = Script(*sequence)
    chosen = verified(model, "调度", 3, set(), approve)
    assert chosen == data[1::2]
    assert len(model.calls) == 12
    for i, question in enumerate(data):
        assert model.calls[2 * i + 1]["题干"] == question["stem"]
        assert "correctAnswer" not in model.calls[2 * i + 1]


def test_failed_second_gap_discards_earlier_ai_and_never_makes_a_third_try():
    model = Script(
        draft(), {"answer": "A"}, draft("第二道"), {"answer": "B"}, draft("第三道"), {"answer": ""}
    )
    assert verified(model, "调度", 3, set(), approve) == []
    assert len(model.calls) == 6


@pytest.mark.parametrize(
    "failure", [TimeoutError(), ProviderError("PROVIDER_TIMEOUT"), ProviderError("MODEL_UNAVAILABLE")]
)
def test_service_failure_does_not_trigger_a_new_generation_round(failure):
    model = Script(draft(), failure)
    assert verified(model, "调度", 1, set(), approve) == []
    assert len(model.calls) == 2


def test_duplicates_open_candidates_and_unsafe_content_never_reach_solver():
    for invalid in [
        draft("原题？"),
        draft("写出观点", kind="OPEN"),
        draft("这个人是谁？姓名：合成甲"),
        draft(correctAnswer="Z"),
    ]:
        model = Script(invalid, draft(), {"answer": "A"})
        assert verified(model, "调度", 1, {wording(" 原 题? ")}, approve) == [draft()]
        assert len(model.calls) == 3
        assert "选项" not in model.calls[1]


def test_explicit_answer_in_stem_or_choice_is_not_an_independent_check():
    first = draft("错误示例。答 案：Ａ。")
    second = draft(options=[{"label": "A", "text": "就绪（正确）"}, {"label": "B", "text": "阻塞"}])
    model = Script(first, second)
    assert verified(model, "调度", 1, set(), approve) == []
    assert len(model.calls) == 2 and all("选项" not in turn for turn in model.calls)
