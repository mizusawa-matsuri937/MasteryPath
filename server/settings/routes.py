"""UC-12E。更新、校验修订号与记录审计同事务完成。"""

from fastapi import APIRouter

from server.context import ApiError, Current

from .configuration import Update, current, defaults
from .models import deployment

router = APIRouter(prefix="/admin/settings")


def _conflict() -> ApiError:
    return ApiError(409, "REVISION_CONFLICT", "配置已变更，请刷新后核对新值再保存。")


def _settings(session: Current, change: Update | None = None) -> dict:
    from server.identity import audit, require_admin

    with session.transaction() as (db, learner):
        require_admin(db, learner)
    # 不在数据库事务里等待服务。探测期间可能退出、失权或被其他管理员抢先保存。
    service = deployment()
    available = service.available()
    with session.transaction(write=change is not None) as (db, learner):
        require_admin(db, learner)
        if service != deployment():
            raise _conflict()
        revision, previous = current(db, service)
        if change is not None:
            if change.revision != revision:
                raise _conflict()
            proposed = change.values.model_dump()
            model = proposed["model"]
            unconfigured = model is None and service.default is None
            if model != previous["model"] and not unconfigured and model not in available:
                raise ApiError(422, "MODEL_UNAVAILABLE", "所选模型不可用，请刷新并选择已就绪的模型。")
            if previous != proposed:
                result = db.execute(
                    """UPDATE system_settings SET revision=revision+1,
                           login_attempts=:loginAttempts,lock_minutes=:lockMinutes,
                           coach_steps=:coachSteps,mastery_threshold=:masteryThreshold,
                           model=:model,chunk_size=:chunkSize,chunk_overlap=:chunkOverlap
                       WHERE id=1 AND revision=:revision""",
                    {
                        **proposed,
                        "revision": revision,
                        "model": None if model == service.default else model,
                    },
                )
                if result.rowcount != 1:
                    raise _conflict()
                audit(
                    db,
                    learner,
                    "SETTINGS_CHANGED",
                    "system",
                    session.services.clock(),
                    reason=change.reason,
                    before=previous,
                    after=proposed,
                )
                revision += 1
                previous = proposed
        return {
            "revision": revision,
            "values": previous,
            "defaults": defaults(service),
            "models": available,
        }


@router.get("")
def read_settings(session: Current):
    return _settings(session)


@router.put("")
def save_settings(change: Update, session: Current):
    return _settings(session, change)
