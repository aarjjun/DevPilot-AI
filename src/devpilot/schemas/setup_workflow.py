from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from devpilot.schemas.project_info import ProjectInfo


class WorkflowStatus(StrEnum):
    """Terminal setup workflow status."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"


class WorkflowStepName(StrEnum):
    """Ordered setup workflow steps."""

    CLONE = "clone"
    ANALYZE = "analyze"
    PLAN_SETUP = "plan_setup"
    ENVIRONMENT_CHECK = "environment_check"
    HUMAN_APPROVAL = "human_approval"
    INSTALL = "install"
    RUN = "run"
    FAILURE_RECOVERY = "failure_recovery"
    CAPTURE_LOGS = "capture_logs"


class WorkflowStepStatus(StrEnum):
    """Individual setup workflow step status."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class CommandPlan(BaseModel):
    """A deterministic command selected by the setup workflow."""

    args: list[str]
    cwd: Path
    reason: str
    timeout_seconds: float
    service_name: str | None = None
    service_role: str | None = None
    expected_url: str | None = None


class DetectedDatabase(BaseModel):
    """Database dependency detected from manifests or Docker Compose."""

    name: str
    source: str
    requires_service: bool = True


class SetupExecutionPlan(BaseModel):
    """Deterministic setup plan produced after repository analysis."""

    repository_path: Path
    stack_summary: str
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    has_backend: bool = False
    has_frontend: bool = False
    is_monorepo: bool = False
    docker_supported: bool = False
    databases: list[DetectedDatabase] = Field(default_factory=list)
    install_plans: list[CommandPlan] = Field(default_factory=list)
    service_plans: list[CommandPlan] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CommandExecution(BaseModel):
    """Structured command execution output captured by TerminalTool."""

    args: list[str]
    cwd: Path
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool
    succeeded: bool


class WorkflowStepResult(BaseModel):
    """Structured result for a single workflow step."""

    name: WorkflowStepName
    status: WorkflowStepStatus
    duration_ms: float
    message: str
    command: CommandPlan | None = None
    execution: CommandExecution | None = None


class EnvironmentCheckResult(BaseModel):
    """Result of comparing required executables with the local environment."""

    required_executables: list[str] = Field(default_factory=list)
    available_executables: list[str] = Field(default_factory=list)
    missing_executables: list[str] = Field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return not self.missing_executables


class CapturedLogs(BaseModel):
    """Captured install and run logs."""

    install_stdout: str | None = None
    install_stderr: str | None = None
    run_stdout: str | None = None
    run_stderr: str | None = None


class SetupWorkflowRequest(BaseModel):
    """Input for a deterministic repository setup workflow run."""

    repository_url: str
    workspace_root: Path
    branch: str | None = None
    clone_depth: int | None = 1
    install_timeout_seconds: float = 600
    run_timeout_seconds: float = 30
    max_install_retries: int = 1
    max_run_retries: int = 1
    require_human_approval: bool = False


class SetupWorkflowResult(BaseModel):
    """Final deterministic setup workflow result."""

    status: WorkflowStatus
    repository_url: str
    repository_path: Path | None = None
    commit_sha: str | None = None
    project_info: ProjectInfo | None = None
    environment: EnvironmentCheckResult | None = None
    execution_plan: SetupExecutionPlan | None = None
    install_plan: CommandPlan | None = None
    run_plan: CommandPlan | None = None
    logs: CapturedLogs = Field(default_factory=CapturedLogs)
    steps: list[WorkflowStepResult] = Field(default_factory=list)
    error: str | None = None
