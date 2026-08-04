import operator
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from devpilot.agents.setup_agents import (
    CloneAgent,
    DependencyInstallAgent,
    EnvironmentAgent,
    FailureRecoveryAgent,
    HumanApprovalAgent,
    LogCaptureAgent,
    RepositoryAnalysisAgent,
    RuntimeAgent,
    SetupPlanningAgent,
)
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.setup_workflow import (
    CapturedLogs,
    CommandExecution,
    CommandPlan,
    EnvironmentCheckResult,
    SetupWorkflowRequest,
    SetupWorkflowResult,
    WorkflowStatus,
    WorkflowStepName,
    WorkflowStepResult,
)
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.environment_tool import EnvironmentReport
from devpilot.tools.git_tool import CloneResult
from devpilot.tools.terminal_tool import TerminalCommand, TerminalResult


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


class SetupGraphState(TypedDict, total=False):
    """LangGraph state for the setup workflow."""

    request: SetupWorkflowRequest
    repository_path: Path
    commit_sha: str
    project_info: ProjectInfo
    environment: EnvironmentCheckResult
    install_plan: CommandPlan | None
    run_plan: CommandPlan | None
    install_execution: CommandExecution
    run_execution: CommandExecution
    install_attempts: int
    run_attempts: int
    approved: bool
    logs: CapturedLogs
    steps: Annotated[list[WorkflowStepResult], operator.add]
    error: str | None


class SetupWorkflow:
    """LangGraph-backed setup workflow with routing, retries, recovery, and approval."""

    def __init__(
        self,
        *,
        git_tool: GitToolProtocol | None = None,
        terminal_tool: TerminalToolProtocol | None = None,
        environment_tool: EnvironmentToolProtocol | None = None,
        security_policy: LocalSecurityPolicy | None = None,
        progress_callback: Callable[[WorkflowStepName, str, WorkflowStepResult | None], None]
        | None = None,
    ) -> None:
        self._clone_agent = CloneAgent(git_tool=git_tool, security_policy=security_policy)
        self._analysis_agent = RepositoryAnalysisAgent(security_policy=security_policy)
        self._planning_agent = SetupPlanningAgent()
        self._environment_agent = EnvironmentAgent(
            environment_tool=environment_tool,
            security_policy=security_policy,
        )
        self._approval_agent = HumanApprovalAgent()
        self._install_agent = DependencyInstallAgent(
            terminal_tool=terminal_tool,
            security_policy=security_policy,
        )
        self._runtime_agent = RuntimeAgent(
            terminal_tool=terminal_tool,
            security_policy=security_policy,
        )
        self._recovery_agent = FailureRecoveryAgent()
        self._log_capture_agent = LogCaptureAgent()
        self._progress_callback = progress_callback
        self._graph = self._compile_graph()

    def run(self, request: SetupWorkflowRequest) -> SetupWorkflowResult:
        initial_state: SetupGraphState = {
            "request": request,
            "logs": CapturedLogs(),
            "steps": [],
            "install_attempts": 0,
            "run_attempts": 0,
            "error": None,
        }
        try:
            final_state = self._graph.invoke(initial_state)
        except Exception as exc:
            return SetupWorkflowResult(
                status=WorkflowStatus.FAILED,
                repository_url=request.repository_url,
                logs=initial_state["logs"],
                steps=initial_state["steps"],
                error=str(exc),
            )

        return self._to_result(final_state)

    def _compile_graph(self):
        graph = StateGraph(SetupGraphState)
        retry_policy = RetryPolicy(max_attempts=2)

        graph.add_node("clone_agent", self._clone_node, retry_policy=retry_policy)
        graph.add_node("repository_agent", self._repository_node, retry_policy=retry_policy)
        graph.add_node("environment_agent", self._environment_node, retry_policy=retry_policy)
        graph.add_node("planning_agent", self._planning_node, retry_policy=retry_policy)
        graph.add_node("human_approval_agent", self._approval_node)
        graph.add_node("install_agent", self._install_node, retry_policy=retry_policy)
        graph.add_node("runtime_agent", self._runtime_node, retry_policy=retry_policy)
        graph.add_node("failure_recovery_agent", self._recovery_node)
        graph.add_node("log_capture_agent", self._log_capture_node)

        graph.add_edge(START, "clone_agent")
        graph.add_edge("clone_agent", "repository_agent")
        graph.add_edge("repository_agent", "environment_agent")
        graph.add_edge("repository_agent", "planning_agent")
        graph.add_edge(["environment_agent", "planning_agent"], "human_approval_agent")
        graph.add_conditional_edges(
            "human_approval_agent",
            self._route_after_approval,
            {
                "install": "install_agent",
                "recover": "failure_recovery_agent",
            },
        )
        graph.add_conditional_edges(
            "install_agent",
            self._route_after_install,
            {
                "retry_install": "install_agent",
                "run": "runtime_agent",
                "recover": "failure_recovery_agent",
            },
        )
        graph.add_conditional_edges(
            "runtime_agent",
            self._route_after_run,
            {
                "retry_run": "runtime_agent",
                "capture_logs": "log_capture_agent",
                "recover": "failure_recovery_agent",
            },
        )
        graph.add_edge("failure_recovery_agent", "log_capture_agent")
        graph.add_edge("log_capture_agent", END)

        return graph.compile()

    def _clone_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.CLONE, "running")
        clone_result, step = self._clone_agent.run(state["request"])
        self._publish_progress(step.name, step.status.value, step)
        return {
            "repository_path": clone_result.destination,
            "commit_sha": clone_result.commit_sha,
            "steps": [step],
        }

    def _repository_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.ANALYZE, "running")
        project_info, step = self._analysis_agent.run(state["repository_path"])
        self._publish_progress(step.name, step.status.value, step)
        return {"project_info": project_info, "steps": [step]}

    def _environment_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.ENVIRONMENT_CHECK, "running")
        environment, step = self._environment_agent.run(state["request"], state["project_info"])
        self._publish_progress(step.name, step.status.value, step)
        return {"environment": environment, "steps": [step]}

    def _planning_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.PLAN_SETUP, "running")
        install_plan, run_plan, step = self._planning_agent.run(
            state["request"],
            state["repository_path"],
            state["project_info"],
        )
        self._publish_progress(step.name, step.status.value, step)
        return {"install_plan": install_plan, "run_plan": run_plan, "steps": [step]}

    def _approval_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.HUMAN_APPROVAL, "running")
        approved, step = self._approval_agent.run(state["request"])
        self._publish_progress(step.name, step.status.value, step)
        return {"approved": approved, "steps": [step]}

    def _install_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.INSTALL, "running")
        execution, step = self._install_agent.run(
            state["request"],
            state.get("install_plan"),
        )
        self._publish_progress(step.name, step.status.value, step)
        logs = state.get("logs", CapturedLogs()).model_copy(
            update={"install_stdout": execution.stdout, "install_stderr": execution.stderr}
        )
        return {
            "install_execution": execution,
            "install_attempts": state.get("install_attempts", 0) + 1,
            "logs": logs,
            "steps": [step],
        }

    def _runtime_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.RUN, "running")
        execution, step = self._runtime_agent.run(
            state["request"],
            state.get("run_plan"),
        )
        self._publish_progress(step.name, step.status.value, step)
        logs = state.get("logs", CapturedLogs()).model_copy(
            update={"run_stdout": execution.stdout, "run_stderr": execution.stderr}
        )
        return {
            "run_execution": execution,
            "run_attempts": state.get("run_attempts", 0) + 1,
            "logs": logs,
            "steps": [step],
        }

    def _recovery_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.FAILURE_RECOVERY, "running")
        error = self._failure_reason(state)
        step = self._recovery_agent.run(error)
        self._publish_progress(step.name, step.status.value, step)
        return {"error": error, "steps": [step]}

    def _log_capture_node(self, state: SetupGraphState) -> SetupGraphState:
        self._publish_progress(WorkflowStepName.CAPTURE_LOGS, "running")
        step = self._log_capture_agent.run(state.get("logs", CapturedLogs()))
        self._publish_progress(step.name, step.status.value, step)
        return {"steps": [step]}

    def _publish_progress(
        self,
        name: WorkflowStepName,
        status: str,
        step: WorkflowStepResult | None = None,
    ) -> None:
        if self._progress_callback is not None:
            self._progress_callback(name, status, step)

    @staticmethod
    def _route_after_approval(state: SetupGraphState) -> Literal["install", "recover"]:
        if not state.get("approved", False):
            return "recover"
        environment = state.get("environment")
        if environment is not None and not environment.compatible:
            return "recover"
        return "install"

    @staticmethod
    def _route_after_install(state: SetupGraphState) -> Literal["retry_install", "run", "recover"]:
        execution = state.get("install_execution")
        if execution is None or execution.succeeded:
            return "run"
        if state.get("install_attempts", 0) <= state["request"].max_install_retries:
            return "retry_install"
        return "recover"

    @staticmethod
    def _route_after_run(state: SetupGraphState) -> Literal["retry_run", "capture_logs", "recover"]:
        execution = state.get("run_execution")
        if execution is not None and execution.succeeded:
            return "capture_logs"
        if state.get("run_attempts", 0) <= state["request"].max_run_retries:
            return "retry_run"
        return "recover"

    @staticmethod
    def _failure_reason(state: SetupGraphState) -> str:
        if not state.get("approved", True):
            return "Human approval was not granted."

        environment = state.get("environment")
        if environment is not None and not environment.compatible:
            return "Missing required executables: " + ", ".join(environment.missing_executables)

        install_execution = state.get("install_execution")
        if install_execution is not None and not install_execution.succeeded:
            return "Dependency installation failed."

        run_execution = state.get("run_execution")
        if run_execution is not None and not run_execution.succeeded:
            return "Project run command failed."

        return state.get("error") or "Workflow failed."

    @staticmethod
    def _to_result(state: SetupGraphState) -> SetupWorkflowResult:
        error = state.get("error")
        run_execution = state.get("run_execution")
        status = (
            WorkflowStatus.SUCCEEDED
            if error is None and run_execution is not None and run_execution.succeeded
            else WorkflowStatus.FAILED
        )
        return SetupWorkflowResult(
            status=status,
            repository_url=state["request"].repository_url,
            repository_path=state.get("repository_path"),
            commit_sha=state.get("commit_sha"),
            project_info=state.get("project_info"),
            environment=state.get("environment"),
            install_plan=state.get("install_plan"),
            run_plan=state.get("run_plan"),
            logs=state.get("logs", CapturedLogs()),
            steps=state.get("steps", []),
            error=error,
        )
