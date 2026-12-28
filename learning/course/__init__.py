"""课程目录、教师题库与作业期限策略。"""

from fastapi import APIRouter

from . import assignments, bank, catalog

router = APIRouter()
router.include_router(catalog.router)
router.include_router(bank.router)
router.include_router(assignments.router)
