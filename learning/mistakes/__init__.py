"""本人课程错题、校对与同类题练习。"""

from fastapi import APIRouter

from . import images, routes, similar, suggest

router = APIRouter()
router.include_router(images.router)
router.include_router(suggest.router)
router.include_router(routes.router)
router.include_router(similar.router)
