"""Mini Program sign-in and review subscriptions. No client-specified account IDs."""

from fastapi import APIRouter

from . import auth, subscriptions

router = APIRouter(prefix="/wechat")
router.include_router(auth.router)
router.include_router(subscriptions.router)
