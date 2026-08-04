from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness response."""

    status: Literal["ok"] = "ok"
    service: str
    version: str
    environment: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReadinessCheck(BaseModel):
    """Single dependency readiness check."""

    name: str
    status: Literal["ok", "degraded", "unavailable"]
    detail: str | None = None


class ReadinessResponse(BaseModel):
    """Readiness response."""

    status: Literal["ok", "degraded", "unavailable"]
    checks: list[ReadinessCheck]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))

