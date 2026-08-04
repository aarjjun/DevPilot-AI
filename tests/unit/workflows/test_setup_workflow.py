import json
from pathlib import Path

from devpilot.schemas.setup_workflow import (
    SetupWorkflowRequest,
    WorkflowStatus,
    WorkflowStepName,
)
from devpilot.tools.environment_tool import EnvironmentReport, ToolVersion
from devpilot.tools.git_tool import CloneResult
from devpilot.tools.terminal_tool import TerminalCommand, TerminalResult
from devpilot.workflows.setup_workflow import SetupWorkflow


class FakeGitTool:
    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    def clone_repository(
        self,
        url: str,
        destination: Path | str,
        *,
        branch: str | None = None,
        depth: int | None = 1,
    ) -> CloneResult:
        repo_path = Path(destination)
        repo_path.mkdir(parents=True, exist_ok=True)
        for relative_path, content in self._files.items():
            file_path = repo_path / relative_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(content, encoding="utf-8")
        return CloneResult(
            source_url=url,
            destination=repo_path,
            branch=branch or "main",
            commit_sha="abc123",
        )


class FakeEnvironmentTool:
    def __init__(self, missing: set[str] | None = None) -> None:
        self.requested_executables: list[str] = []
        self._missing = missing or set()

    def collect_report(self, executables: list[str]) -> EnvironmentReport:
        self.requested_executables = executables
        return EnvironmentReport(
            os_name="TestOS",
            os_version="1",
            machine="x86_64",
            python_version="3.12.0",
            tools=[
                ToolVersion(executable=executable, installed=executable not in self._missing)
                for executable in executables
            ],
        )


class FakeTerminalTool:
    def __init__(
        self,
        fail_on: str | None = None,
        fail_times: int | None = None,
        timeout_on: str | None = None,
    ) -> None:
        self.commands: list[TerminalCommand] = []
        self._fail_on = fail_on
        self._fail_times = fail_times
        self._timeout_on = timeout_on

    def run(self, command: TerminalCommand, *, check: bool = False) -> TerminalResult:
        self.commands.append(command)
        command_matches = self._fail_on is not None and self._fail_on in command.args
        if command_matches and self._fail_times is not None:
            failed = len(
                [seen for seen in self.commands if self._fail_on and self._fail_on in seen.args]
            ) <= self._fail_times
        else:
            failed = command_matches
        timed_out = self._timeout_on is not None and self._timeout_on in command.args
        return TerminalResult(
            args=command.args,
            cwd=command.cwd or Path.cwd(),
            exit_code=-1 if timed_out else 1 if failed else 0,
            stdout=(
                "VITE v7.0.0 ready in 300 ms\n"
                "Local: http://localhost:5173/\n"
                if timed_out
                else f"ran {' '.join(command.args)}"
            ),
            stderr="failure" if failed else "",
            duration_ms=1,
            timed_out=timed_out,
        )


def test_setup_workflow_runs_clone_analyze_env_install_run_and_logs(tmp_path: Path) -> None:
    package_json = json.dumps(
        {
            "packageManager": "pnpm@9.0.0",
            "scripts": {"dev": "next dev"},
            "dependencies": {"next": "15.0.0", "react": "19.0.0"},
        }
    )
    env_tool = FakeEnvironmentTool()
    terminal_tool = FakeTerminalTool()
    workflow = SetupWorkflow(
        git_tool=FakeGitTool(
            {
                "package.json": package_json,
                "pnpm-lock.yaml": "",
                "app/page.tsx": "export default function Page() { return null }",
            }
        ),
        environment_tool=env_tool,
        terminal_tool=terminal_tool,
    )

    result = workflow.run(
        SetupWorkflowRequest(
            repository_url="https://github.com/acme/web.git",
            workspace_root=tmp_path,
        )
    )

    assert result.status == WorkflowStatus.SUCCEEDED
    assert [step.name for step in result.steps] == [
        WorkflowStepName.CLONE,
        WorkflowStepName.ANALYZE,
        WorkflowStepName.ENVIRONMENT_CHECK,
        WorkflowStepName.PLAN_SETUP,
        WorkflowStepName.HUMAN_APPROVAL,
        WorkflowStepName.INSTALL,
        WorkflowStepName.RUN,
        WorkflowStepName.CAPTURE_LOGS,
    ]
    assert result.project_info is not None
    assert [framework.name for framework in result.project_info.frameworks] == ["Next.js", "React"]
    assert result.environment is not None
    assert {"git", "node", "pnpm"}.issubset(set(result.environment.required_executables))
    assert [command.args for command in terminal_tool.commands] == [
        ["pnpm", "install"],
        ["pnpm", "run", "dev"],
    ]
    assert result.logs.install_stdout == "ran pnpm install"
    assert result.logs.run_stdout == "ran pnpm run dev"


def test_setup_workflow_stops_when_environment_is_missing_tools(tmp_path: Path) -> None:
    workflow = SetupWorkflow(
        git_tool=FakeGitTool({"requirements.txt": "fastapi", "app/main.py": ""}),
        environment_tool=FakeEnvironmentTool(missing={"python"}),
        terminal_tool=FakeTerminalTool(),
    )

    result = workflow.run(
        SetupWorkflowRequest(
            repository_url="https://github.com/acme/api.git",
            workspace_root=tmp_path,
        )
    )

    assert result.status == WorkflowStatus.FAILED
    assert result.environment is not None
    assert result.environment.missing_executables == ["python"]
    assert any(step.name == WorkflowStepName.FAILURE_RECOVERY for step in result.steps)
    assert result.steps[-1].name == WorkflowStepName.CAPTURE_LOGS


def test_setup_workflow_returns_failed_result_when_install_fails(tmp_path: Path) -> None:
    workflow = SetupWorkflow(
        git_tool=FakeGitTool(
            {
                "package.json": json.dumps({"scripts": {"start": "node index.js"}}),
                "package-lock.json": "{}",
                "index.js": "console.log('ok')",
            }
        ),
        environment_tool=FakeEnvironmentTool(),
        terminal_tool=FakeTerminalTool(fail_on="ci"),
    )

    result = workflow.run(
        SetupWorkflowRequest(
            repository_url="https://github.com/acme/node-api.git",
            workspace_root=tmp_path,
        )
    )

    assert result.status == WorkflowStatus.FAILED
    assert result.install_plan is not None
    assert result.install_plan.args == ["npm", "ci"]
    assert result.logs.install_stderr == "failure"
    assert result.steps[-1].name == WorkflowStepName.CAPTURE_LOGS


def test_setup_workflow_retries_install_before_run(tmp_path: Path) -> None:
    terminal_tool = FakeTerminalTool(fail_on="install", fail_times=1)
    workflow = SetupWorkflow(
        git_tool=FakeGitTool(
            {
                "package.json": json.dumps({"scripts": {"start": "node index.js"}}),
                "index.js": "console.log('ok')",
            }
        ),
        environment_tool=FakeEnvironmentTool(),
        terminal_tool=terminal_tool,
    )

    result = workflow.run(
        SetupWorkflowRequest(
            repository_url="https://github.com/acme/node-api.git",
            workspace_root=tmp_path,
            max_install_retries=1,
        )
    )

    assert result.status == WorkflowStatus.SUCCEEDED
    assert [command.args for command in terminal_tool.commands] == [
        ["npm", "install"],
        ["npm", "install"],
        ["npm", "run", "start"],
    ]


def test_setup_workflow_treats_ready_dev_server_timeout_as_success(tmp_path: Path) -> None:
    terminal_tool = FakeTerminalTool(timeout_on="dev")
    workflow = SetupWorkflow(
        git_tool=FakeGitTool(
            {
                "package.json": json.dumps(
                    {
                        "scripts": {"dev": "vite --host 0.0.0.0"},
                        "dependencies": {"vite": "latest", "react": "latest"},
                    }
                ),
                "package-lock.json": "{}",
                "src/main.tsx": "console.log('ok')",
            }
        ),
        environment_tool=FakeEnvironmentTool(),
        terminal_tool=terminal_tool,
    )

    result = workflow.run(
        SetupWorkflowRequest(
            repository_url="https://github.com/acme/vite-app.git",
            workspace_root=tmp_path,
        )
    )

    assert result.status == WorkflowStatus.SUCCEEDED
    assert result.steps[-2].name == WorkflowStepName.RUN
    assert result.steps[-2].execution is not None
    assert result.steps[-2].execution.timed_out is True
    assert result.steps[-2].execution.succeeded is True
    assert result.steps[-2].message == "Project run command reached a long-running ready state."
