from typing import Annotated, Literal, get_args

from pydantic import AfterValidator, Field, StringConstraints

from server.inputs import Input, ObjectId, require_content

Cause = Literal["概念不清", "公式记错", "计算失误", "审题不清", "方法不会"]
CAUSES = get_args(Cause)
Body = Annotated[
    str,
    StringConstraints(min_length=1, max_length=4000, pattern=r"^[^\x00]+$"),
    AfterValidator(require_content),
]


class Draft(Input):
    scopeId: ObjectId
    questionId: ObjectId | None = None
    attemptId: ObjectId | None = None
    pointId: ObjectId | None = None
    stem: Body
    answer: Body


class Confirmation(Draft):
    pointId: ObjectId
    cause: Cause | None = None
    imageId: ObjectId | None = None
    clientId: ObjectId | None = None


class Revision(Input):
    revision: int = Field(ge=1, le=2**63 - 2)
    pointId: ObjectId
    stem: Body
    answer: Body
    cause: Cause | None
