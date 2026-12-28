from typing import Annotated, Literal
from unicodedata import category

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .context import ApiError


def has_content(value: str) -> bool:
    return any(not c.isspace() and category(c) not in {"Cc", "Cf"} for c in value)


def require_content(value: str) -> str:
    if not has_content(value):
        raise ValueError("名称不能为空。")
    return value


Name = Annotated[
    str,
    StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$"),
    AfterValidator(require_content),
]
ObjectId = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class LibraryInput(Input):
    name: Name


class PointInput(Input):
    id: ObjectId | None = None
    name: Name
    type: Literal["记忆", "流程", "概念", "设计"]
    active: bool = True
    # 兼容旧客户端回传完整模块。只接受与已存快照完全相同的展示字段。
    mastery: float | None = None
    mastered: bool | None = None
    dueAt: str | None = None
    roundId: str | None = None


class ModuleInput(Input):
    id: ObjectId | None = None
    title: Name
    points: list[PointInput] = Field(default_factory=list, max_length=500)


class PathInput(Input):
    topic: str = Field(max_length=120, pattern=r"^[^\x00-\x1f]*$")
    goal: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")
    libraryIds: list[ObjectId] = Field(default_factory=list, max_length=100)

    @field_validator("topic")
    @classmethod
    def non_empty_topic(cls, value: str) -> str:
        if not has_content(value):
            raise ApiError(422, "EMPTY_TOPIC", "请填写学习主题。")
        return value


class PathUpdate(PathInput):
    revision: int = Field(ge=1, le=2**63 - 2)
    modules: list[ModuleInput] = Field(max_length=200)
    goal: str = Field(max_length=2000, pattern=r"^[^\x00]*$")
    libraryIds: list[ObjectId] = Field(max_length=100)


class SearchInput(Input):
    query: Annotated[str, AfterValidator(require_content)] = Field(
        min_length=1, max_length=2000, pattern=r"^[^\x00]*$"
    )


class RetryInput(Input):
    allowOcr: bool = False
