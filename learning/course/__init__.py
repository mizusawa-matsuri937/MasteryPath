"""课程目录、教师题库与作业期限策略。"""

from fastapi import APIRouter

from . import assignments

router = APIRouter()
router.include_router(assignments.router)
