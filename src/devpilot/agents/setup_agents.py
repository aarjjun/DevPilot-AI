import json
import re
from pathlib import Path
from time import perf_counter
from typing import Protocol
from uuid import uuid4

from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.setup_workflow import (
    CapturedLogs,
    CommandExecution,
    CommandPlan,
    EnvironmentCheckResult,
    SetupWorkflowRequest,
    WorkflowStepName,
    WorkflowStepResult,
    WorkflowStepStatus,
)
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.setup_strategies import SetupStrategyEngine
from devpilot.tools.environment_tool import EnvironmentReport, EnvironmentTool
from devpilot.tools.file_system_tool import FileSystemTool
from devpilot.tools.git_tool import CloneResult, GitTool
from devpilot.tools.terminal_tool import TerminalCommand, TerminalResult, TerminalTool


class GitToolProtocol(Protocol):
    def clone_repository(
        self,
        url: str,
        destination: Path | str,
        *,
        branch: str | None = None,
        depth: int | None = 1,
    ) -> CloneResult: ...


class TerminalToolProtocol(Protocol):
    def run(self, command: TerminalCommand, *, check: bool = False) -> TerminalResult: ...


class EnvironmentToolProtocol(Protocol):
    def collect_report(self, executables: list[str]) -> EnvironmentReport: ...


class CloneAgent:
    """Clone repositories through GitTool."""

    def __init__(
        self,
        git_tool: GitToolProtocol | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._git_tool = git_tool
        self._security_policy = security_policy

    def run(self, request: SetupWorkflowRequest) -> tuple[CloneResult, WorkflowStepResult]:
        start = perf_counter()
        git_tool = self._git_tool or GitTool(
            workspace_root=request.workspace_root,
            security_policy=self._security_policy,
        )
        destination = request.workspace_root / dedicated_repository_directory_name(
            request.repository_url
        )
        clone_result = git_tool.clone_repository(
            request.repository_url,
            destination,
            branch=request.branch,
            depth=request.clone_depth,
        )
        return clone_result, step(
            WorkflowStepName.CLONE,
            WorkflowStepStatus.SUCCEEDED,
            start,
            f"Cloned repository to {clone_result.destination}.",
        )


class RepositoryAnalysisAgent:
    """Run deterministic repository analysis."""

    def __init__(self, *, security_policy: LocalSecurityPolicy | None = None) -> None:
        self._security_policy = security_policy

    def run(self, repository_path: Path) -> tuple[ProjectInfo, WorkflowStepResult]:
        start = perf_counter()
        file_system_tool = FileSystemTool(
            workspace_root=repository_path,
            security_policy=self._security_policy,
        )
        project_info = RepositoryAgent(file_system_tool=file_system_tool).analyze()
        return project_info, step(
            WorkflowStepName.ANALYZE,
            WorkflowStepStatus.SUCCEEDED,
            start,
            "Repository analyzed deterministically.",
        )


class SetupPlanningAgent:
    """Select deterministic install and run commands from ProjectInfo."""

    def __init__(self, strategy_engine: SetupStrategyEngine | None = None) -> None:
        self._strategy_engine = strategy_engine or SetupStrategyEngine()

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> tuple[CommandPlan | None, CommandPlan | None, WorkflowStepResult]:
        start = perf_counter()
        install_plan = self._strategy_engine.install_plan(request, repository_path, project_info)
        run_plan = self._strategy_engine.run_plan(request, repository_path, project_info)
        planned = sum(1 for plan in (install_plan, run_plan) if plan is not None)
        return install_plan, run_plan, step(
            WorkflowStepName.PLAN_SETUP,
            WorkflowStepStatus.SUCCEEDED,
            start,
            f"Prepared {planned} deterministic setup command plan(s).",
        )


class EnvironmentAgent:
    """Check local runtime requirements for a project."""

    def __init__(
        self,
        environment_tool: EnvironmentToolProtocol | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._environment_tool = environment_tool
        self._security_policy = security_policy

    def run(
        self,
        request: SetupWorkflowRequest,
        project_info: ProjectInfo,
    ) -> tuple[EnvironmentCheckResult, WorkflowStepResult]:
        start = perf_counter()
        required = required_executables(project_info.root_path, project_info)
        terminal_tool = TerminalTool(
            workspace_root=request.workspace_root,
            security_policy=self._security_policy,
        )
        environment_tool = self._environment_tool or EnvironmentTool(
            terminal_tool=terminal_tool,
            security_policy=self._security_policy,
        )
        report = environment_tool.collect_report(required)
        available = sorted(tool.executable for tool in report.tools if tool.installed)
        missing = sorted(tool.executable for tool in report.tools if not tool.installed)
        result = EnvironmentCheckResult(
            required_executables=required,
            available_executables=available,
            missing_executables=missing,
        )
        status = WorkflowStepStatus.SUCCEEDED if result.compatible else WorkflowStepStatus.FAILED
        message = (
            "Environment is compatible."
            if result.compatible
            else "Environment is missing tools."
        )
        return result, step(WorkflowStepName.ENVIRONMENT_CHECK, status, start, message)


class HumanApprovalAgent:
    """Pause the graph when setup actions require human approval."""

    def run(self, request: SetupWorkflowRequest) -> tuple[bool, WorkflowStepResult]:
        start = perf_counter()
        if not request.require_human_approval:
            return True, step(
                WorkflowStepName.HUMAN_APPROVAL,
                WorkflowStepStatus.SKIPPED,
                start,
                "Human approval was not required.",
            )

        from langgraph.types import interrupt

        response = interrupt(
            {
                "message": "Approve dependency installation and project startup?",
                "repository_url": request.repository_url,
            }
        )
        approved = bool(response.get("approved")) if isinstance(response, dict) else bool(response)
        return approved, step(
            WorkflowStepName.HUMAN_APPROVAL,
            WorkflowStepStatus.SUCCEEDED if approved else WorkflowStepStatus.FAILED,
            start,
            "Human approved setup actions." if approved else "Human rejected setup actions.",
        )


class DependencyInstallAgent:
    """Install dependencies through TerminalTool."""

    def __init__(
        self,
        terminal_tool: TerminalToolProtocol | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._terminal_tool = terminal_tool
        self._security_policy = security_policy

    def run(
        self,
        request: SetupWorkflowRequest,
        plan: CommandPlan | None,
    ) -> tuple[CommandExecution, WorkflowStepResult]:
        start = perf_counter()
        if plan is None:
            execution = empty_execution(request.workspace_root, succeeded=True)
            return execution, step(
                WorkflowStepName.INSTALL,
                WorkflowStepStatus.SKIPPED,
                start,
                "No dependency installation command was detected.",
            )

        execution = execute_command(plan, self._terminal_tool, self._security_policy)
        return execution, step(
            WorkflowStepName.INSTALL,
            WorkflowStepStatus.SUCCEEDED if execution.succeeded else WorkflowStepStatus.FAILED,
            start,
            "Dependency installation completed."
            if execution.succeeded
            else "Dependency installation failed.",
            command=plan,
            execution=execution,
        )


class RuntimeAgent:
    """Run the project through TerminalTool."""

    def __init__(
        self,
        terminal_tool: TerminalToolProtocol | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._terminal_tool = terminal_tool
        self._security_policy = security_policy

    def run(
        self,
        request: SetupWorkflowRequest,
        plan: CommandPlan | None,
    ) -> tuple[CommandExecution, WorkflowStepResult]:
        start = perf_counter()
        if plan is None:
            execution = empty_execution(
                request.workspace_root,
                succeeded=False,
                stderr="No deterministic run command was detected.",
            )
            return execution, step(
                WorkflowStepName.RUN,
                WorkflowStepStatus.FAILED,
                start,
                "No deterministic run command was detected.",
            )

        execution = execute_command(plan, self._terminal_tool, self._security_policy)
        if execution_indicates_server_started(execution):
            execution = execution.model_copy(update={"exit_code": 0, "succeeded": True})
        return execution, step(
            WorkflowStepName.RUN,
            WorkflowStepStatus.SUCCEEDED if execution.succeeded else WorkflowStepStatus.FAILED,
            start,
            run_step_message(execution),
            command=plan,
            execution=execution,
        )


class FailureRecoveryAgent:
    """Normalize failure state for final workflow reporting."""

    def run(self, error: str | None) -> WorkflowStepResult:
        start = perf_counter()
        return step(
            WorkflowStepName.FAILURE_RECOVERY,
            WorkflowStepStatus.SUCCEEDED,
            start,
            error or "Workflow failure was captured for recovery.",
        )


class LogCaptureAgent:
    """Capture logs from install and runtime command output."""

    def run(self, logs: CapturedLogs) -> WorkflowStepResult:
        start = perf_counter()
        output_size = sum(
            len(value)
            for value in (
                logs.install_stdout,
                logs.install_stderr,
                logs.run_stdout,
                logs.run_stderr,
            )
            if value
        )
        return step(
            WorkflowStepName.CAPTURE_LOGS,
            WorkflowStepStatus.SUCCEEDED,
            start,
            f"Captured {output_size} characters of command output.",
        )


def execute_command(
    plan: CommandPlan,
    terminal_tool: TerminalToolProtocol | None,
    security_policy: LocalSecurityPolicy | None = None,
) -> CommandExecution:
    resolved_terminal_tool = terminal_tool or TerminalTool(
        workspace_root=plan.cwd,
        security_policy=security_policy,
    )
    result = resolved_terminal_tool.run(
        TerminalCommand(
            args=plan.args,
            cwd=plan.cwd,
            timeout_seconds=plan.timeout_seconds,
        )
    )
    return CommandExecution(
        args=result.args,
        cwd=result.cwd,
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_ms=result.duration_ms,
        timed_out=result.timed_out,
        succeeded=result.succeeded,
    )


def required_executables(repository_path: Path, project_info: ProjectInfo) -> list[str]:
    return SetupStrategyEngine().required_executables(repository_path, project_info)


def repository_directory_name(repository_url: str) -> str:
    match = re.search(
        r"github\.com[:/][^/]+/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        repository_url,
    )
    if match:
        return match.group("repo")
    return "repository"


def dedicated_repository_directory_name(repository_url: str) -> str:
    return f"{repository_directory_name(repository_url)}-{uuid4().hex[:8]}"


def preferred_package_script(package_json_path: Path) -> str | None:
    data = json.loads(package_json_path.read_text(encoding="utf-8"))
    scripts = data.get("scripts", {})
    if not isinstance(scripts, dict):
        return None
    for script_name in ("dev", "start", "serve"):
        if script_name in scripts:
            return script_name
    return None


def command(
    args: list[str],
    cwd: Path,
    reason: str,
    timeout_seconds: float = 600,
) -> CommandPlan:
    return CommandPlan(args=args, cwd=cwd, reason=reason, timeout_seconds=timeout_seconds)


def empty_execution(
    cwd: Path,
    *,
    succeeded: bool,
    stderr: str = "",
) -> CommandExecution:
    return CommandExecution(
        args=[],
        cwd=cwd,
        exit_code=0 if succeeded else 1,
        stdout="",
        stderr=stderr,
        duration_ms=0,
        timed_out=False,
        succeeded=succeeded,
    )


def execution_indicates_server_started(execution: CommandExecution) -> bool:
    if not execution.timed_out:
        return False

    output = f"{execution.stdout}\n{execution.stderr}".lower()
    failure_terms = (
        "error:",
        "exception",
        "failed",
        "cannot find",
        "not found",
        "eaddrinuse",
        "traceback",
    )
    if any(term in output for term in failure_terms):
        return False

    startup_terms = (
        "local:",
        "network:",
        "ready in",
        "compiled successfully",
        "listening on",
        "server running",
        "started server",
        "http://localhost",
        "http://127.0.0.1",
    )
    return any(term in output for term in startup_terms)


def run_step_message(execution: CommandExecution) -> str:
    if execution.succeeded and execution.timed_out:
        return "Project run command reached a long-running ready state."
    if execution.succeeded:
        return "Project run command completed."
    return "Project run command failed."


def step(
    name: WorkflowStepName,
    status: WorkflowStepStatus,
    start_time: float,
    message: str,
    *,
    command: CommandPlan | None = None,
    execution: CommandExecution | None = None,
) -> WorkflowStepResult:
    return WorkflowStepResult(
        name=name,
        status=status,
        duration_ms=round((perf_counter() - start_time) * 1000, 2),
        message=message,
        command=command,
        execution=execution,
    )
