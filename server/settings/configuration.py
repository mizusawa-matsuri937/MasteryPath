"""每次业务操作在调用方的事务中读取一份配置，不缓存可变全局状态。"""

from sqlite3 import Connection
from typing import Annotated

from pydantic import AfterValidator, Field, model_validator

from learning.providers.chat import Chat
from server.context import ApiError
from server.inputs import Input, require_content

from .models import Deployment, deployment


class Parameters(Input):
    loginAttempts: int = Field(ge=1, le=100)
    lockMinutes: int = Field(ge=1, le=1440)
    coachSteps: int = Field(ge=1, le=12)
    masteryThreshold: float = Field(gt=0, le=1, allow_inf_nan=False)
    model: Annotated[str, Field(min_length=1, max_length=200)] | None
    chunkSize: int = Field(ge=1, le=4000)
    chunkOverlap: int = Field(ge=0, lt=4000)

    @model_validator(mode="after")
    def check_overlap(self):
        if self.chunkOverlap >= self.chunkSize:
            raise ApiError(422, "INVALID_INPUT", "重叠字符数必须小于分段长度。")
        return self


class Update(Input):
    revision: int = Field(ge=1, le=2**63 - 2)
    values: Parameters
    reason: Annotated[str, AfterValidator(require_content)] = Field(
        min_length=1, max_length=500, pattern=r"^[^\x00]*$"
    )


def defaults(service: Deployment) -> dict:
    return {
        "loginAttempts": 5,
        "lockMinutes": 15,
        "coachSteps": 12,
        "masteryThreshold": 0.8,
        "model": service.default,
        "chunkSize": 800,
        "chunkOverlap": 80,
    }


def current(db: Connection, service: Deployment) -> tuple[int, dict]:
    row = db.execute(
        """SELECT revision,login_attempts AS loginAttempts,lock_minutes AS lockMinutes,
                  coach_steps AS coachSteps,mastery_threshold AS masteryThreshold,
                  model,chunk_size AS chunkSize,chunk_overlap AS chunkOverlap
           FROM system_settings WHERE id=1"""
    ).fetchone()
    if row is None:
        raise ApiError(503, "STORAGE_UNAVAILABLE", "配置暂时无法读取，请稍后重试。")
    snapshot = dict(row)
    revision = snapshot.pop("revision")
    if snapshot["model"] is None:
        snapshot["model"] = service.default
    return revision, snapshot


def values(db: Connection) -> dict:
    return current(db, deployment())[1]


def index_options(db: Connection) -> dict[str, int]:
    settings = values(db)
    return {"chunk_size": settings["chunkSize"], "overlap": settings["chunkOverlap"]}


def chat(db: Connection) -> Chat:
    """只构造本次请求的适配器。撤销许可后交由原有模型不可用流程处理。"""
    provider = Chat.from_env()
    service = deployment(provider)
    _, snapshot = current(db, service)
    model = snapshot["model"]
    return Chat(provider.endpoint, model if model in service.approved else "")
