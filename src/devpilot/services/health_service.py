from pathlib import Path
from typing import Literal

from devpilot.config.settings import Settings
from devpilot.schemas.health import HealthResponse, ReadinessCheck, ReadinessResponse


class HealthService:
    """Provides liveness and readiness data for the API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def health(self) -> HealthResponse:
        return HealthResponse(
            service=self._settings.app_name,
            version=self._settings.app_version,
            environment=self._settings.environment,
        )

    def readiness(self) -> ReadinessResponse:
        checks = [
            ReadinessCheck(
                name="api",
                status="ok",
                detail="FastAPI application is ready to accept requests.",
            ),
            self._llm_readiness(),
            self._chroma_readiness(),
        ]
        return ReadinessResponse(status=self._overall_status(checks), checks=checks)

    def _llm_readiness(self) -> ReadinessCheck:
        if self._settings.llm_api_key:
            return ReadinessCheck(
                name="llm",
                status="ok",
                detail=f"{self._settings.llm_provider} API key is configured.",
            )
        return ReadinessCheck(
            name="llm",
            status="degraded",
            detail="No LLM API key is configured; AI explanation endpoints are unavailable.",
        )

    def _chroma_readiness(self) -> ReadinessCheck:
        path = Path(self._settings.chroma_path).resolve()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return ReadinessCheck(
                name="chromadb",
                status="unavailable",
                detail=f"ChromaDB storage path is not writable: {exc}",
            )
        return ReadinessCheck(
            name="chromadb",
            status="ok",
            detail="ChromaDB storage path is writable.",
        )

    @staticmethod
    def _overall_status(checks: list[ReadinessCheck]) -> Literal["ok", "degraded", "unavailable"]:
        statuses = {check.status for check in checks}
        if "unavailable" in statuses:
            return "unavailable"
        if "degraded" in statuses:
            return "degraded"
        return "ok"
