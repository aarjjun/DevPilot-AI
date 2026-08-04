from fastapi import APIRouter

from devpilot.api.v1.health import router as health_router
from devpilot.api.v1.logs import router as logs_router
from devpilot.api.v1.repositories import router as repositories_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(logs_router)
api_router.include_router(repositories_router)
