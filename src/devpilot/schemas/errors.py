from typing import Any

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Stable error response returned by API exception handlers."""

    error: str
    message: str
    request_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)

