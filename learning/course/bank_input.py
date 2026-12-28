"""手工录入、批量预览和确认使用同一套题型与判分校验。"""

from sqlite3 import Connection
from typing import Literal

from pydantic import Field

from server.assessment import cards
from server.context import ApiError
from server.inputs import Input, ObjectId, has_content

KINDS = {"单选题": "SINGLE", "简答题": "SHORT", "开放题": "OPEN"}


class Option(Input):
    label: str
    text: str


class Question(Input):
    pointId: ObjectId
    kind: Literal["SINGLE", "SHORT", "OPEN"]
    stem: str
    options: list[Option] = Field(default_factory=list, max_length=4)
    correctAnswer: str | None = None
    explanation: str | None = None
    direction: str | None = None

    def validated(self) -> dict:
        if not has_content(self.stem) or len(self.stem) > 4000:
            raise invalid("题干须为 1 至 4000 字的非空文本。")
        answer = self.correctAnswer or ""
        if self.kind != "OPEN" and not has_content(answer):
            raise invalid("单选题和简答题必须填写正确答案。")
        if self.kind == "SINGLE":
            labels = [choice.label for choice in self.options]
            texts = [choice.text for choice in self.options]
            if (
                len(labels) < 2
                or labels != list("ABCD"[: len(labels)])
                or any(not has_content(text) or len(text) > 1000 for text in texts)
            ):
                raise invalid("请从 A 起依次填写 2 至 4 个选项，每项不超过 1000 字。")
            if len(set(texts)) != len(texts) or set(labels).intersection(texts):
                raise invalid("选项正文不能重复或与选项标签混淆。")
            if answer not in labels and answer not in texts:
                raise invalid("答案须为一个已填写的选项标签或唯一正确的选项正文。")
        elif self.options:
            raise invalid("简答题和开放题的选项须留空。")
        if len(answer) > 4000 or len(self.explanation or "") > 4000 or len(self.direction or "") > 1000:
            raise invalid("答案和解析各不超过 4000 字，提示不超过 1000 字。")
        return cards.validate_card(self.model_dump(exclude={"pointId"}))


def invalid(message: str) -> ApiError:
    return ApiError(422, "INVALID_CARD", message)


class Points:
    """按本课启用点精确匹配。重名时只接受标识，避免误绑。"""

    def __init__(self, db: Connection, course: str):
        self.by_id = dict(
            db.execute("SELECT id,name FROM points WHERE scope_id=? AND active=1", (course,))
        )
        self.names = {}
        for point, name in self.by_id.items():
            self.names[name] = None if name in self.names else point

    def from_row(self, row: tuple[str, ...]) -> dict:
        key, kind, stem, *rest = row
        if key in self.by_id:
            point = key
        elif key not in self.names:
            raise invalid("未找到本班启用的知识点，请核对名称或标识。")
        elif not (point := self.names[key]):
            raise invalid("本班有多个同名的启用知识点，请改填知识点标识。")
        if kind not in KINDS:
            raise invalid("题型须为单选题、简答题或开放题。")
        answer, explanation, direction = rest[4:]
        question = Question(
            pointId=point,
            kind=KINDS[kind],
            stem=stem,
            options=[Option(label=k, text=v) for k, v in zip("ABCD", rest[:4], strict=True) if v],
            correctAnswer=answer or None,
            explanation=explanation or None,
            direction=direction or None,
        )
        return {"pointId": point, "pointName": self.by_id[point], **question.validated()}
