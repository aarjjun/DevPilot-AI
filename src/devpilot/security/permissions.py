from dataclasses import dataclass
from enum import StrEnum


class ToolType(StrEnum):
    """Local tool categories controlled by the user."""

    GIT = "git"
    DOCKER = "docker"
    SHELL = "shell"
    FILESYSTEM = "filesystem"
    NETWORK = "network"
    ENVIRONMENT = "environment"


@dataclass(frozen=True)
class ToolPermission:
    """Permission for one local tool category."""

    tool: ToolType
    allowed: bool = True
    reason: str | None = None


class ToolPermissionSet:
    """User-controlled local tool permissions."""

    def __init__(self, permissions: dict[ToolType | str, bool] | None = None) -> None:
        defaults = {tool: True for tool in ToolType}
        if permissions:
            for tool, allowed in permissions.items():
                defaults[ToolType(tool)] = allowed
        self._permissions = defaults

    def check(self, tool: ToolType) -> ToolPermission:
        allowed = self._permissions.get(tool, False)
        return ToolPermission(
            tool=tool,
            allowed=allowed,
            reason=None if allowed else f"{tool.value} tool is disabled by local permissions.",
        )

    def require(self, tool: ToolType) -> None:
        permission = self.check(tool)
        if not permission.allowed:
            from devpilot.tools.exceptions import ToolPermissionError

            raise ToolPermissionError(permission.reason or f"{tool.value} tool is disabled.")

    def as_dict(self) -> dict[str, bool]:
        return {tool.value: allowed for tool, allowed in self._permissions.items()}
