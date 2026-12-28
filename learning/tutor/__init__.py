"""学习服务的业务入口。所有路由统一挂载到 /api/v1 下。"""

from fastapi import APIRouter

from . import cards, dialogue, maps, reports

router = APIRouter()
for module in (cards, dialogue, maps, reports):
    router.include_router(module.router)
