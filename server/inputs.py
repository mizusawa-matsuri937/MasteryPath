from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .context import ApiError

Name = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]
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
        if not value:
            raise ApiError(422, "EMPTY_TOPIC", "请填写学习主题。")
        return value


class PathUpdate(PathInput):
    revision: int = Field(ge=1, le=2**63 - 2)
    modules: list[ModuleInput] = Field(max_length=200)
    goal: str = Field(max_length=2000, pattern=r"^[^\x00]*$")
    libraryIds: list[ObjectId] = Field(max_length=100)


class SearchInput(Input):
    query: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*$")


class RetryInput(Input):
    allowOcr: bool = False
