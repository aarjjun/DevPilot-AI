from collections.abc import Callable
from pathlib import Path

from devpilot.security.audit import SecurityAuditEvent, SecurityAuditLogger
from devpilot.security.permissions import ToolPermissionSet, ToolType
from devpilot.security.risk import CommandRiskAssessment, DangerousCommandClassifier
from devpilot.tools.exceptions import ToolApprovalRequired, ToolSecurityError

ApprovalProvider = Callable[[list[str], CommandRiskAssessment], bool]


class LocalSecurityPolicy:
    """Local-first security policy for AI tool execution."""

    def __init__(
        self,
        *,
        permissions: ToolPermissionSet | None = None,
        audit_logger: SecurityAuditLogger | None = None,
        approval_provider: ApprovalProvider | None = None,
        command_classifier: DangerousCommandClassifier | None = None,
    ) -> None:
        self.permissions = permissions or ToolPermissionSet()
        self.audit_logger = audit_logger or SecurityAuditLogger()
        self.approval_provider = approval_provider
        self.command_classifier = command_classifier or DangerousCommandClassifier()

    def require_tool(self, tool: ToolType) -> None:
        self.permissions.require(tool)

    def require_workspace_path(self, path: Path, workspace_root: Path | None) -> Path:
        resolved = path.resolve()
        if workspace_root is not None and not _is_relative_to(resolved, workspace_root.resolve()):
            raise ToolSecurityError(f"Path escapes workspace root: {path}")
        return resolved

    def assess_command(self, args: list[str]) -> CommandRiskAssessment:
        return self.command_classifier.classify(args)

    def require_command_approval(self, args: list[str], assessment: CommandRiskAssessment) -> None:
        if not assessment.requires_approval:
            return
        if self.approval_provider and self.approval_provider(args, assessment):
            return
        raise ToolApprovalRequired(args=args, assessment=assessment)

    def audit(
        self,
        *,
        tool: ToolType,
        operation: str,
        status: str,
        risk: str | None = None,
        workspace_root: Path | None = None,
        command: list[str] | None = None,
        path: Path | str | None = None,
        message: str | None = None,
        metadata: dict | None = None,
    ) -> None:
        self.audit_logger.record(
            SecurityAuditEvent(
                tool=tool.value,
                operation=operation,
                status=status,
                risk=risk,
                workspace_root=str(workspace_root) if workspace_root else None,
                command=command,
                path=str(path) if path else None,
                message=message,
                metadata=metadata or {},
            )
        )


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
