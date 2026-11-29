"""Root API router aggregating backend endpoint modules."""

from fastapi import APIRouter

from app.api.errors import ErrorEnvelope
from app.api.routes.accounts import router as accounts_router
from app.api.routes.health import router as health_router
from app.api.routes.navigation import router as navigation_router
from app.api.routes.resources import router as resources_router
from app.api.routes.runs import router as runs_router

api_router = APIRouter()
api_router.include_router(health_router)


for router in (accounts_router, resources_router, runs_router, navigation_router):
    api_router.include_router(
        router,
        prefix="/api/v1",
        responses={
            status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 413, 422, 429, 503)
        },
    )
