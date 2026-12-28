import pytest

from learning.tutor import markers


@pytest.mark.parametrize(
    "sample",
    [
        "$f[n]=x[0]+x[1]$",
        "$$[1]+[2]=[3]$$",
        r"\( [1] + [2] \) 和 \[ [1] \]",
        "arr[0][1] 或 fn()[2]",
        "代码 `看[1]或 [2]`",
        "```py\n[1] + [2]\n```",
        "数字链接 [1](notes)",
        "https://example.invalid/[1]",
        "标签[1][图表] 和 [图表][1]",
        "定义 [1]: https://example.invalid",
        "~~~\na = [1]\n~~~",
        "b[i][1]、[0]、[01]",
    ],
)
def test_math_and_code_are_not_citations_even_when_split_between_packets(sample):
    text = f"{sample}。依据[1][2]与【 1 】及［9］。"
    expected = sample + "。依据[1][2]与[1]及。"
    for chunks in ([text], text, *[[text[:i], text[i:]] for i in range(len(text) + 1)]):
        assert "".join(markers.validate(chunks, 2)) == expected
    assert markers.numbers(expected) == [1, 2, 1]
    assert "".join(markers.validate([expected], 0)) == sample + "。依据与及。"
    assert markers.original(text) == sample + "。依据（1）（2）与（1）及（9）。"
