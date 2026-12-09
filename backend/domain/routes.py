"""Mount school timing, protected silence and adjustment workflow APIs."""
from fastapi import APIRouter

from domain import calendar_routes, review_routes

router = APIRouter()
router.include_router(calendar_routes.router)
router.include_router(review_routes.router)
