from typing import Annotated

from fastapi import APIRouter, Depends

from devpilot.api.dependencies import get_health_service
from devpilot.schemas.health import HealthResponse, ReadinessResponse
from devpilot.services.health_service import HealthService

router = APIRouter()

HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]


@router.get("/health", response_model=HealthResponse)
async def health(
    health_service: HealthServiceDep,
) -> HealthResponse:
    """Return process liveness."""
    return health_service.health()


@router.get("/readiness", response_model=ReadinessResponse)
async def readiness(
    health_service: HealthServiceDep,
) -> ReadinessResponse:
    """Return dependency readiness."""
    return health_service.readiness()
