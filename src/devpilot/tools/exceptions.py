class ToolError(Exception):
    """Base exception for deterministic tool failures."""


class ToolSecurityError(ToolError):
    """Raised when a tool operation violates a safety boundary."""


class ToolExecutionError(ToolError):
    """Raised when a tool operation cannot be completed."""


class ToolPermissionError(ToolSecurityError):
    """Raised when a local tool is disabled by user permissions."""


class ToolApprovalRequired(ToolSecurityError):
    """Raised when a dangerous command requires explicit human approval."""

    def __init__(self, *, args: list[str], assessment) -> None:
        self.args_list = args
        self.assessment = assessment
        super().__init__(
            "Command requires approval before execution: "
            f"{' '.join(args)} ({assessment.risk.value})"
        )
