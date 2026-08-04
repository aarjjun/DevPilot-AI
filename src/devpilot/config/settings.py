import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from devpilot.config.local_config import LocalConfigStore
from devpilot.version import __version__

Environment = Literal["development", "test", "staging", "production"]


def default_runtime_workspace_root() -> str:
    if os.name == "nt":
        system_drive = os.environ.get("SystemDrive", "C:")
        return str(Path(f"{system_drive}\\") / "DevPilot" / "workspace")
    return "~/.devpilot/workspace"


def default_cors_origins() -> list[AnyHttpUrl | str]:
    return [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env files."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="DEVPILOT_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "DevPilot AI"
    app_version: str = __version__
    environment: Environment = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = False
    cors_origins: list[AnyHttpUrl | str] = Field(default_factory=default_cors_origins)
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_api_key: str | None = None
    llm_provider: str = "gemini"
    llm_model: str | None = None
    llm_api_key: str | None = None
    ai_retries: int = 2
    ai_total_tokens_limit: int = 32_000
    chroma_path: str = "~/.devpilot/indexes/chroma"
    runtime_workspace_root: str = Field(default_factory=default_runtime_workspace_root)
    database_url: str = "sqlite:///~/.devpilot/database/history.db"
    database_pool_size: int = 5
    database_max_overflow: int = 10
    database_echo: bool = False
    security_audit_log_path: str = "~/.devpilot/logs/security-audit.jsonl"
    tool_permissions: dict[str, bool] = Field(
        default_factory=lambda: {
            "git": True,
            "docker": True,
            "shell": True,
            "filesystem": True,
            "network": True,
            "environment": True,
        }
    )

    @property
    def debug(self) -> bool:
        return self.environment in {"development", "test"}

    @model_validator(mode="after")
    def resolve_local_runtime_paths(self) -> "Settings":
        """Resolve local-first runtime paths relative to the project root."""
        base_path = _project_root()
        self.chroma_path = _resolve_path(self.chroma_path, base_path)
        self.runtime_workspace_root = _resolve_path(self.runtime_workspace_root, base_path)
        self.security_audit_log_path = _resolve_path(self.security_audit_log_path, base_path)
        self.database_url = _resolve_sqlite_url(self.database_url, base_path)
        self._load_local_cli_config()
        return self

    def _load_local_cli_config(self) -> None:
        if self.environment == "test":
            self.llm_model = self.llm_model or self.gemini_model
            self.llm_api_key = self.llm_api_key or self.gemini_api_key
            return
        store = LocalConfigStore()
        store.ensure()
        config = store.read_config()
        self.llm_provider = self.llm_provider or config.provider
        if self.llm_provider == "gemini" and self.gemini_model != "gemini-2.5-flash":
            self.llm_model = self.llm_model or self.gemini_model
        else:
            self.llm_provider = config.provider
            self.llm_model = self.llm_model or config.model
        api_key = self.llm_api_key or self.gemini_api_key or store.read_api_key()
        self.llm_api_key = api_key
        if self.llm_provider == "gemini":
            self.gemini_model = self.llm_model or self.gemini_model
            self.gemini_api_key = api_key


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolve_path(value: str, base_path: Path) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    return str((base_path / path).resolve())


def _resolve_sqlite_url(value: str, base_path: Path) -> str:
    if not value.startswith("sqlite:///"):
        return value
    raw_path = value.removeprefix("sqlite:///")
    if raw_path == ":memory:":
        return value
    return f"sqlite:///{_resolve_path(raw_path, base_path)}"
