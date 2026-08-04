import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class SecurityAuditEvent:
    """Structured local audit event for tool usage."""

    tool: str
    operation: str
    status: str
    risk: str | None = None
    workspace_root: str | None = None
    command: list[str] | None = None
    path: str | None = None
    message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


class SecurityAuditLogger:
    """Append-only local JSONL audit logger."""

    def __init__(self, audit_log_path: Path | str | None = None) -> None:
        self._audit_log_path = Path(audit_log_path or _default_audit_log_path())

    def record(self, event: SecurityAuditEvent) -> None:
        self._audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._audit_log_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(_jsonable(asdict(event)), sort_keys=True) + "\n")


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _default_audit_log_path() -> Path:
    return Path(__file__).resolve().parents[3] / "runtime" / "logs" / "security-audit.jsonl"
