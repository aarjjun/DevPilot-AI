import argparse
import asyncio
import json
import re
import sys
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from time import perf_counter, sleep
from typing import Annotated
from uuid import uuid4

import typer
from pydantic import BaseModel
from rich import box
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text
from rich.tree import Tree
from sqlalchemy.exc import SQLAlchemyError

from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.agents.setup_agents import CloneAgent, RepositoryAnalysisAgent, required_executables
from devpilot.ai.runtime import LLMRuntime
from devpilot.config.local_config import RECOMMENDED_MODELS, SUPPORTED_PROVIDERS, LocalConfigStore
from devpilot.config.settings import Settings, get_settings
from devpilot.db import Base
from devpilot.db.session import create_database_engine, create_session_factory
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_intelligence import RepositoryQuestionInput
from devpilot.schemas.setup_workflow import (
    CapturedLogs,
    CommandPlan,
    EnvironmentCheckResult,
    SetupExecutionPlan,
    SetupWorkflowRequest,
    SetupWorkflowResult,
    WorkflowStatus,
    WorkflowStepName,
)
from devpilot.security.audit import SecurityAuditLogger
from devpilot.security.permissions import ToolPermissionSet
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.services.health_service import HealthService
from devpilot.services.repository_intelligence_service import RepositoryIntelligenceService
from devpilot.services.repository_service import RepositoryService
from devpilot.services.service_manager import ServiceManager
from devpilot.setup_strategies import SetupStrategyEngine
from devpilot.tools.environment_tool import EnvironmentTool
from devpilot.tools.file_system_tool import FileSystemTool
from devpilot.tools.terminal_tool import TerminalCommand, TerminalTool
from devpilot.version import __version__

PHASE_HINTS = {
    WorkflowStepName.CLONE: "Clone repository into the DevPilot workspace.",
    WorkflowStepName.ANALYZE: "Detect stack, manifests, Docker, CI, and entrypoints.",
    WorkflowStepName.ENVIRONMENT_CHECK: "Verify required local tools are installed.",
    WorkflowStepName.PLAN_SETUP: "Choose setup commands using the Strategy Engine.",
    WorkflowStepName.HUMAN_APPROVAL: "Apply local command approval policy.",
    WorkflowStepName.INSTALL: "Install project dependencies. This can take several minutes.",
    WorkflowStepName.RUN: "Start the app and detect server readiness.",
    WorkflowStepName.FAILURE_RECOVERY: "Capture failure context for debugger recovery.",
    WorkflowStepName.CAPTURE_LOGS: "Capture terminal logs and write the final report.",
}

console = Console(safe_box=True)
UI_BOX = box.ROUNDED if "utf" in (console.encoding or "").lower() else box.ASCII
SUCCESS_BOX = box.DOUBLE if "utf" in (console.encoding or "").lower() else box.ASCII_DOUBLE_HEAD
app = typer.Typer(
    name="devpilot",
    help="CLI-first AI developer setup agent.",
    no_args_is_help=True,
    rich_markup_mode="rich",
    add_completion=False,
)
auth_app = typer.Typer(help="Manage LLM provider authentication.", rich_markup_mode="rich")
config_app = typer.Typer(help="Manage local DevPilot configuration.", rich_markup_mode="rich")
app.add_typer(auth_app, name="auth", help="Authenticate and switch AI providers.")
app.add_typer(config_app, name="config", help="Configure local CLI preferences.")


class AuthProbeOutput(BaseModel):
    message: str


def main(argv: Sequence[str] | None = None) -> int:
    settings = get_settings()
    command_args = list(argv) if argv is not None else sys.argv[1:]
    if not command_args:
        maybe_show_first_run_splash(argv, settings)
        render_help()
        return 0
    maybe_show_first_run_splash(argv, settings)
    if command_args[0] == "help":
        render_help()
        return 0
    maybe_show_compact_header(command_args, settings)
    try:
        app(args=list(argv) if argv is not None else None, standalone_mode=False)
        return 0
    except typer.Exit as exc:
        return int(exc.exit_code or 0)
    except KeyboardInterrupt:
        console.print("\n[bold yellow]Setup interrupted by user.[/bold yellow]")
        return 130
    except SystemExit as exc:
        if exc.code not in (None, 0):
            render_error(str(exc.code))
            return 1
        return 0
    except Exception as exc:
        render_error(str(exc))
        return 1


def _args(**kwargs) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


def _run(code: int) -> None:
    raise typer.Exit(code)


def maybe_show_first_run_splash(argv: Sequence[str] | None, settings: Settings) -> None:
    if argv is not None:
        return
    command_args = sys.argv[1:]
    if command_args[:2] == ["config", "splash"]:
        return
    store = LocalConfigStore()
    config = store.read_config()
    if not config.splash_enabled or config.first_run_complete:
        return
    render_splash(settings)
    sleep(1.4)
    store.mark_first_run_complete()


def maybe_show_compact_header(command_args: list[str], settings: Settings) -> None:
    if command_args[0] in {"version", "about", "--help", "-h"}:
        return
    if "--help" in command_args or "-h" in command_args:
        return
    render_compact_header(settings)


def ascii_logo() -> str:
    try:
        from pyfiglet import Figlet

        return Figlet(font="small").renderText("DevPilot AI").rstrip()
    except Exception:
        return r"""
 ___          ___ _ _      _     _   ___ ___
|   \ _____ _| _ (_) |___ | |_  /_\ |_ _|_ _|
| |) / -_) V /  _/ | / _ \|  _|/ _ \ | | | |
|___/\___|\_/|_| |_|_\___/ \__/_/ \_\___|___|
""".strip()


def render_splash(settings: Settings) -> None:
    config = LocalConfigStore().read_config()
    console.clear()
    console.print(
        Panel(
            Text(ascii_logo(), style="bold cyan"),
            box=UI_BOX,
            border_style="cyan",
            padding=(1, 2),
        )
    )
    info = Table.grid(padding=(0, 2))
    info.add_column(style="dim")
    info.add_column(style="bold")
    info.add_row("Created by", "Arjun A")
    info.add_row("GitHub", "https://github.com/aarjjun")
    info.add_row("LinkedIn", "https://www.linkedin.com/in/arjunanoop/")
    info.add_row("Website", "https://imarjunofficial.onrender.com/")
    info.add_row("Version", settings.app_version)
    info.add_row("Provider", f"{config.provider} / {config.model}")
    info.add_row("Workspace", str(Path(settings.runtime_workspace_root)))
    console.print(
        Panel(info, title="Local AI Developer Setup Agent", border_style="blue", box=UI_BOX)
    )


def render_compact_header(settings: Settings) -> None:
    config = LocalConfigStore().read_config()
    grid = Table.grid(expand=True)
    grid.add_column(justify="left")
    grid.add_column(justify="right")
    grid.add_row(
        f"[bold cyan]DevPilot AI[/bold cyan] [dim]v{settings.app_version}[/dim]",
        (
            f"[dim]Provider:[/dim] {config.provider}  "
            f"[dim]Workspace:[/dim] {Path(settings.runtime_workspace_root)}"
        ),
    )
    console.print(Panel(grid, box=UI_BOX, border_style="cyan"))


def render_help() -> None:
    render_compact_header(get_settings())
    tree = Tree("[bold]DevPilot command map[/bold]")
    project = tree.add("[cyan]Project Commands[/cyan]")
    project.add("setup <github-url>    Clone, analyze, install, start, and report")
    project.add("run [path]           Start services for an already setup repository")
    project.add("analyze <path>        Deterministically inspect a repository")
    project.add("explain [path]        Explain stack and structure")
    project.add("history               Show setup history")
    ai = tree.add("[magenta]AI Commands[/magenta]")
    ai.add("chat [path]           Ask grounded repository questions")
    auth = tree.add("[green]Authentication[/green]")
    auth.add("auth login            Select provider and save API key")
    auth.add("auth status           Show active provider")
    auth.add("auth switch           Switch provider")
    auth.add("auth test             Verify provider, model, and API key")
    config = tree.add("[yellow]Configuration[/yellow]")
    config.add("config                Show local config")
    config.add("config splash off     Disable first-run splash")
    diagnostics = tree.add("[blue]Diagnostics & Runtime[/blue]")
    diagnostics.add("doctor                Check local tools and readiness")
    diagnostics.add("ps                    Show managed services")
    diagnostics.add("logs [service]        Show setup or service logs")
    diagnostics.add("stop [service]        Stop managed services")
    diagnostics.add("restart <service>     Restart a managed service")
    diagnostics.add("attach                Reconnect to managed service status")
    diagnostics.add("self-test             Verify installation and local runtime")
    utilities = tree.add("[white]Utilities[/white]")
    utilities.add("about                 Show project and author info")
    utilities.add("version               Print version")
    utilities.add("update                Show update instructions")
    console.print(tree)
    console.print(
        Panel(
            Markdown(
                """
**Examples**

```powershell
devpilot auth login
devpilot setup https://github.com/vercel/next.js
devpilot chat
devpilot logs frontend
```
"""
            ),
            border_style="cyan",
            box=UI_BOX,
        )
    )


def render_error(message: str) -> None:
    console.print(
        Panel(
            Markdown(
                f"""
**Something needs attention.**

{message}

Try `devpilot doctor` to inspect your local environment, or `devpilot logs` for recent output.
"""
            ),
            title="DevPilot",
            border_style="red",
            box=UI_BOX,
        )
    )


def render_ai_chat_error(exc: Exception) -> None:
    message = str(exc)
    lowered = message.lower()
    if "resource_exhausted" in lowered or "quota" in lowered or "429" in lowered:
        body = """
**Repository chat is connected, but the active AI provider rejected the request.**

The active provider returned a quota/rate-limit error.

Try:

```powershell
devpilot auth status
devpilot auth switch
```

Or wait for quota to reset and ask again.
"""
    else:
        body = f"""
**Repository chat could not complete this answer.**

{message}
"""
    console.print(Panel(Markdown(body), title="DevPilot chat", border_style="yellow", box=UI_BOX))


@app.command(help="Clone, analyze, install, optionally start services, and write a guide.")
def setup(
    github_url: str = typer.Argument(..., help="HTTPS github.com repository URL."),
    branch: str | None = typer.Option(None, "--branch", help="Branch or tag to clone."),
    workspace: str | None = typer.Option(None, "--workspace", help="Override workspace path."),
    require_approval: bool = typer.Option(False, "--require-approval", help="Require approval."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Accept safe setup prompts."),
    no_start: bool = typer.Option(False, "--no-start", help="Install only; do not start services."),
) -> None:
    _run(
        cmd_setup(
            _args(
                github_url=github_url,
                branch=branch,
                workspace=workspace,
                require_approval=require_approval,
                yes=yes,
                no_start=no_start,
            ),
            get_settings(),
        )
    )


@app.command(help="Analyze a local repository deterministically.")
def analyze(path: Annotated[Path, typer.Argument(exists=True, file_okay=False)]) -> None:
    _run(cmd_analyze(_args(path=str(path)), get_settings()))


@app.command(help="Start detected services for an already setup repository.")
def run(
    path: Annotated[Path | None, typer.Argument(file_okay=False)] = None,
    yes: bool = typer.Option(False, "--yes", "-y", help="Start all detected services."),
) -> None:
    _run(cmd_run(_args(path=str(path) if path else None, yes=yes), get_settings()))


@app.command(help="Explain the latest or selected repository without guessing.")
def explain(path: Annotated[Path | None, typer.Argument(file_okay=False)] = None) -> None:
    _run(cmd_explain(_args(path=str(path) if path else None), get_settings()))


@app.command(help="Ask grounded questions using the repository index and RAG.")
def chat(path: Annotated[Path | None, typer.Argument(file_okay=False)] = None) -> None:
    _run(cmd_chat(_args(path=str(path) if path else None), get_settings()))


@app.command(help="Check local tools, storage, provider, and readiness.")
def doctor() -> None:
    _run(cmd_doctor(_args(), get_settings()))


@app.command("ps", help="Show DevPilot-managed background services.")
def ps_command() -> None:
    _run(cmd_ps(_args(), get_settings()))


@app.command(help="Stop DevPilot-managed services.")
def stop(
    service: Annotated[
        str | None,
        typer.Argument(help="backend, frontend, database, or service name."),
    ] = None,
) -> None:
    _run(cmd_stop(_args(service=service), get_settings()))


@app.command(help="Restart a DevPilot-managed service.")
def restart(
    service: Annotated[
        str,
        typer.Argument(help="backend, frontend, database, or service name."),
    ],
) -> None:
    _run(cmd_restart(_args(service=service), get_settings()))


@app.command(help="Reconnect to the current DevPilot-managed services.")
def attach() -> None:
    _run(cmd_attach(_args(), get_settings()))


@app.command(help="Show setup or managed service logs.")
def logs(
    service: Annotated[
        str | None,
        typer.Argument(help="backend, frontend, database, or latest."),
    ] = None,
) -> None:
    _run(cmd_logs(_args(service=service), get_settings()))


@app.command(help="Show repository setup history.")
def history() -> None:
    _run(cmd_history(_args(), get_settings()))


@app.command(help="Show version.")
def version() -> None:
    _run(cmd_version(_args(), get_settings()))


@app.command(help="Show update instructions.")
def update() -> None:
    _run(cmd_update(_args(), get_settings()))


@app.command(help="Show DevPilot project and author information.")
def about() -> None:
    _run(cmd_about(_args(), get_settings()))


@app.command("self-test", help="Verify installation, local storage, tools, provider, and network.")
def self_test() -> None:
    _run(cmd_self_test(_args(), get_settings()))


@auth_app.command("login", help="Select provider and securely save an API key.")
def auth_login() -> None:
    _run(cmd_auth_login(_args(), get_settings()))


@auth_app.command("status", help="Show active provider and credential status.")
def auth_status() -> None:
    _run(cmd_auth_status(_args(), get_settings()))


@auth_app.command("switch", help="Switch active provider.")
def auth_switch() -> None:
    _run(cmd_auth_switch(_args(), get_settings()))


@auth_app.command("logout", help="Remove saved API key.")
def auth_logout() -> None:
    _run(cmd_auth_logout(_args(), get_settings()))


@auth_app.command("providers", help="List supported LLM providers.")
def auth_providers() -> None:
    _run(cmd_auth_providers(_args(), get_settings()))


@auth_app.command("test", help="Make a small provider call to verify auth works.")
def auth_test() -> None:
    _run(cmd_auth_test(_args(), get_settings()))


@config_app.callback(invoke_without_command=True)
def config_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        _run(cmd_config(_args(), get_settings()))


@config_app.command("splash", help="Turn the first-run/about splash on or off.")
def config_splash(value: str = typer.Argument(..., help="on or off")) -> None:
    _run(cmd_config_splash(_args(value=value), get_settings()))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devpilot",
        description="CLI-first AI developer setup agent.",
    )
    parser.set_defaults(func=cmd_help)
    subcommands = parser.add_subparsers(dest="command")

    auth = subcommands.add_parser("auth", help="Manage LLM provider authentication.")
    auth_subcommands = auth.add_subparsers(dest="auth_command")
    auth.set_defaults(func=cmd_auth_help)
    auth_subcommands.add_parser("login", help="Select provider and save API key.").set_defaults(
        func=cmd_auth_login
    )
    auth_subcommands.add_parser("status", help="Show active provider status.").set_defaults(
        func=cmd_auth_status
    )
    auth_subcommands.add_parser("switch", help="Switch active provider.").set_defaults(
        func=cmd_auth_switch
    )
    auth_subcommands.add_parser("logout", help="Remove saved API key.").set_defaults(
        func=cmd_auth_logout
    )
    auth_subcommands.add_parser("providers", help="List supported providers.").set_defaults(
        func=cmd_auth_providers
    )
    auth_subcommands.add_parser("test", help="Verify provider, model, and API key.").set_defaults(
        func=cmd_auth_test
    )

    setup = subcommands.add_parser("setup", help="Clone, analyze, install, run, and report.")
    setup.add_argument("github_url")
    setup.add_argument("--branch")
    setup.add_argument("--workspace")
    setup.add_argument("--require-approval", action="store_true")
    setup.add_argument("--yes", "-y", action="store_true", help="Accept safe setup prompts.")
    setup.add_argument(
        "--no-start",
        action="store_true",
        help="Install only; do not start services.",
    )
    setup.set_defaults(func=cmd_setup)

    doctor = subcommands.add_parser("doctor", help="Check local DevPilot dependencies.")
    doctor.set_defaults(func=cmd_doctor)

    analyze = subcommands.add_parser("analyze", help="Analyze a local repository.")
    analyze.add_argument("path")
    analyze.set_defaults(func=cmd_analyze)

    run_existing = subcommands.add_parser("run", help="Start services for an existing setup.")
    run_existing.add_argument("path", nargs="?")
    run_existing.add_argument("--yes", "-y", action="store_true")
    run_existing.set_defaults(func=cmd_run)

    explain = subcommands.add_parser(
        "explain",
        help="Explain a local repository deterministically.",
    )
    explain.add_argument("path", nargs="?")
    explain.set_defaults(func=cmd_explain)

    chat = subcommands.add_parser("chat", help="Ask questions about the latest or selected repo.")
    chat.add_argument("path", nargs="?")
    chat.set_defaults(func=cmd_chat)

    ps = subcommands.add_parser("ps", help="Show DevPilot-managed services.")
    ps.set_defaults(func=cmd_ps)

    stop = subcommands.add_parser("stop", help="Stop DevPilot-managed services.")
    stop.add_argument("service", nargs="?")
    stop.set_defaults(func=cmd_stop)

    logs = subcommands.add_parser("logs", help="Print latest setup or service logs.")
    logs.add_argument("service", nargs="?")
    logs.set_defaults(func=cmd_logs)
    attach = subcommands.add_parser("attach", help="Reconnect to managed service status.")
    attach.set_defaults(func=cmd_attach)
    subcommands.add_parser("history", help="Print setup history.").set_defaults(func=cmd_history)
    subcommands.add_parser("config", help="Print active configuration.").set_defaults(
        func=cmd_config
    )
    subcommands.add_parser("version", help="Print DevPilot version.").set_defaults(func=cmd_version)
    subcommands.add_parser("update", help="Print update instructions.").set_defaults(
        func=cmd_update
    )
    subcommands.add_parser("self-test", help="Verify installation and local runtime.").set_defaults(
        func=cmd_self_test
    )
    return parser


def cmd_setup(args: argparse.Namespace, settings: Settings) -> int:
    workspace_root = Path(args.workspace or settings.runtime_workspace_root).resolve()
    workspace_root.mkdir(parents=True, exist_ok=True)
    started_at = perf_counter()
    print_header("DevPilot setup")
    print(f"Repository : {args.github_url}")
    print(f"Workspace  : {workspace_root}")
    print("Plan       : clone -> analyze -> plan -> environment -> install -> start -> report")
    print("Estimate   : small repos 1-3 min, Node/Docker repos 3-10+ min")
    print()

    policy = _security_policy(settings)
    request = SetupWorkflowRequest(
        repository_url=args.github_url,
        workspace_root=workspace_root,
        branch=args.branch,
        require_human_approval=args.require_approval,
    )
    print_phase(WorkflowStepName.CLONE, "running", None)
    clone_result, clone_step = CloneAgent(security_policy=policy).run(request)
    print_phase(clone_step.name, clone_step.status.value, clone_step.message)

    print_phase(WorkflowStepName.ANALYZE, "running", None)
    project_info, analysis_step = RepositoryAnalysisAgent(security_policy=policy).run(
        clone_result.destination
    )
    print_phase(analysis_step.name, analysis_step.status.value, analysis_step.message)
    print_project_info(project_info)
    isolated_config = maybe_isolate_postcss_config(clone_result.destination)
    if isolated_config:
        console.print(
            f"[yellow]Note:[/yellow] Added repo-local PostCSS config to avoid parent config bleed: "
            f"{isolated_config}"
        )
    strategy_engine = SetupStrategyEngine()
    execution_plan = strategy_engine.execution_plan(request, clone_result.destination, project_info)
    print_execution_plan(execution_plan)

    terminal_tool = TerminalTool(workspace_root=clone_result.destination, security_policy=policy)
    logs = CapturedLogs()
    steps = [clone_step, analysis_step]

    venv_python = maybe_create_python_venv(
        args=args,
        repository_path=clone_result.destination,
        project_info=project_info,
        terminal_tool=terminal_tool,
    )
    install_plans = [
        rewrite_python_plan_for_venv(plan, venv_python) for plan in execution_plan.install_plans
    ]
    service_plans = [
        rewrite_python_plan_for_venv(plan, venv_python) for plan in execution_plan.service_plans
    ]
    prepared_env_files = maybe_prepare_env_files(args, clone_result.destination, service_plans)
    if prepared_env_files:
        for env_path in prepared_env_files:
            console.print(f"[green]Prepared[/green] environment file: {env_path}")

    required = strategy_engine.required_executables(clone_result.destination, project_info)
    print_phase(WorkflowStepName.ENVIRONMENT_CHECK, "running", None)
    environment_report = EnvironmentTool(
        terminal_tool=terminal_tool,
        security_policy=policy,
    ).collect_report(required)
    environment = EnvironmentCheckResult(
        required_executables=required,
        available_executables=sorted(
            tool.executable for tool in environment_report.tools if tool.installed
        ),
        missing_executables=sorted(
            tool.executable for tool in environment_report.tools if not tool.installed
        ),
    )
    if not environment.compatible:
        print(f"[FAIL] environment check: Missing {', '.join(environment.missing_executables)}")
        result = SetupWorkflowResult(
            status=WorkflowStatus.FAILED,
            repository_url=args.github_url,
            repository_path=clone_result.destination,
            commit_sha=clone_result.commit_sha,
            project_info=project_info,
            environment=environment,
            execution_plan=execution_plan,
            logs=logs,
            steps=steps,
            error="Missing required executables: " + ", ".join(environment.missing_executables),
        )
        report_path = write_setup_report(result)
        persist_result(settings, request, result)
        print(f"Report     : {report_path or 'not written'}")
        return 1
    print("[OK] environment check: Environment is compatible.")

    for plan in install_plans:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task(f"Installing dependencies: {' '.join(plan.args)}", total=None)
            execution = terminal_tool.run(
                TerminalCommand(args=plan.args, cwd=plan.cwd, timeout_seconds=plan.timeout_seconds)
            )
        logs = logs.model_copy(
            update={
                "install_stdout": join_logs(logs.install_stdout, execution.stdout),
                "install_stderr": join_logs(logs.install_stderr, execution.stderr),
            }
        )
        if not execution.succeeded:
            result = failed_setup_result(
                request=request,
                clone_result=clone_result,
                project_info=project_info,
                environment=environment,
                execution_plan=execution_plan,
                logs=logs,
                error="Dependency installation failed.",
            )
            report_path = write_setup_report(result)
            persist_result(settings, request, result)
            print(f"[FAIL] install: {' '.join(plan.args)}")
            print(f"Report     : {report_path or 'not written'}")
            return 1
        print(f"[OK] install: {' '.join(plan.args)}")

    service_manager = ServiceManager()
    started_services = []
    if service_plans and not args.no_start:
        selected_plans = choose_service_plans(args, execution_plan, service_plans)
        for plan in sort_service_plans(selected_plans):
            service = service_manager.launch(plan, repository_path=clone_result.destination)
            console.print(
                f"[green]Started[/green] {plan.service_role or 'service'} in a new terminal "
                f"(pid {service.pid})."
            )
            checked = service_manager.wait_until_healthy(service)
            started_services.append(checked)
            if checked.health == "healthy":
                console.print(
                    f"[green]Healthy[/green] {checked.role}: {checked.expected_url or 'running'}"
                )
            elif checked.status == "failed":
                console.print(f"[red]Startup failed[/red] {checked.role}. See logs below.")
                render_log_diagnostics(
                    checked.log_path.read_text(encoding="utf-8", errors="replace")
                )
            else:
                console.print(
                    f"[yellow]Started[/yellow] {checked.role}; health is {checked.health}."
                )

    result = SetupWorkflowResult(
        status=WorkflowStatus.SUCCEEDED,
        repository_url=args.github_url,
        repository_path=clone_result.destination,
        commit_sha=clone_result.commit_sha,
        project_info=project_info,
        environment=environment,
        execution_plan=execution_plan,
        install_plan=install_plans[0] if install_plans else None,
        run_plan=service_plans[0] if service_plans else None,
        logs=logs,
        steps=steps,
    )
    guide_path = write_developer_guide(result, execution_plan, started_services)
    report_path = write_setup_report(result)
    persist_result(settings, request, result)

    render_success_screen(
        repository_name=clone_result.destination.name,
        plan=execution_plan,
        install_count=len(install_plans),
        database=database_status(execution_plan, started_services),
        setup_time=round(perf_counter() - started_at, 1),
        services=started_services,
        guide_path=guide_path,
        report_path=report_path,
        settings=settings,
    )
    return 0


def cmd_doctor(args: argparse.Namespace, settings: Settings) -> int:
    print_header("DevPilot doctor")
    readiness = HealthService(settings).readiness()
    console.print(f"[bold]Readiness:[/bold] {readiness.status}")
    table = Table(box=UI_BOX)
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details", overflow="fold")
    for check in readiness.checks:
        table.add_row(check.name, status_label(check.status), check.detail or "")
    console.print(table)

    report = EnvironmentTool(security_policy=_security_policy(settings)).collect_report(
        ["git", "node", "npm", "python", "docker", "go", "cargo"]
    )
    console.print(f"\n[bold]OS:[/bold] {report.os_name} {report.os_version} ({report.machine})")
    tool_table = Table(box=UI_BOX)
    tool_table.add_column("Tool", style="bold")
    tool_table.add_column("Status")
    tool_table.add_column("Version")
    for tool in report.tools:
        tool_table.add_row(
            tool.executable,
            "[green]installed[/green]" if tool.installed else "[yellow]missing[/yellow]",
            tool.raw_version or "",
        )
    console.print(tool_table)
    return 0


def cmd_self_test(args: argparse.Namespace, settings: Settings) -> int:
    print_header("DevPilot self-test")
    store = LocalConfigStore()
    checks: list[tuple[str, str, str]] = []

    checks.append(("package", "ok", f"devpilot {__version__} imported successfully"))

    try:
        store.ensure()
        checks.append(("config", "ok", str(store.config_path)))
    except OSError as exc:
        checks.append(("config", "failed", str(exc)))

    storage_paths = {
        "workspace": store.workspace_path,
        "logs": store.logs_path,
        "history": store.history_path,
        "database": store.database_path,
        "cache": store.cache_path,
    }
    for name, path in storage_paths.items():
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".devpilot-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            checks.append((name, "ok", str(path)))
        except OSError as exc:
            checks.append((name, "failed", f"{path}: {exc}"))

    report = EnvironmentTool(security_policy=_security_policy(settings)).collect_report(
        ["git", "python", "node", "npm", "docker"]
    )
    for tool in report.tools:
        status = "ok"
        if not tool.installed:
            status = "warning" if tool.executable == "docker" else "failed"
        checks.append((tool.executable, status, tool.raw_version or "not installed"))

    config = store.read_config()
    checks.append(("provider", "ok", f"{config.provider} / {config.model}"))
    api_key_status = "ok" if store.read_api_key(provider=config.provider) else "warning"
    checks.append(
        (
            "api_key",
            api_key_status,
            "configured" if api_key_status == "ok" else "not configured",
        )
    )
    checks.append(("network", *_network_check()))

    table = Table(box=UI_BOX)
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details", overflow="fold")
    for name, status, detail in checks:
        table.add_row(name, status_label(status), detail)
    console.print(table)
    failed = any(status == "failed" for _, status, _ in checks)
    return 1 if failed else 0


def cmd_auth_login(args: argparse.Namespace, settings: Settings) -> int:
    store = LocalConfigStore()
    provider = prompt_for_provider()
    config = store.set_provider(provider)
    api_key = Prompt.ask("Enter API key", password=True).strip()
    if not api_key:
        raise SystemExit("API key cannot be empty.")
    store.save_api_key(api_key, provider=config.provider)
    config = store.set_model(prompt_for_model(config.provider, current=config.model))
    console.print(
        Panel(
            (
                "[green]API key saved securely.[/green]\n"
                f"Provider: {config.provider}\n"
                f"Model: {config.model}"
            ),
            title="Authentication Ready",
            border_style="green",
            box=UI_BOX,
        )
    )
    return 0


def cmd_auth_status(args: argparse.Namespace, settings: Settings) -> int:
    store = LocalConfigStore()
    config = store.read_config()
    print_header("DevPilot auth")
    table = Table(box=UI_BOX)
    table.add_column("Setting", style="bold")
    table.add_column("Value")
    table.add_row("Provider", config.provider)
    table.add_row("Model", config.model)
    table.add_row(
        "API key",
        "configured" if store.read_api_key(provider=config.provider) else "not configured",
    )
    table.add_row("Config", str(store.config_path))
    console.print(table)
    return 0


def cmd_auth_switch(args: argparse.Namespace, settings: Settings) -> int:
    store = LocalConfigStore()
    provider = prompt_for_provider()
    config = store.set_provider(provider)
    if Confirm.ask("Select model for this provider?", default=False):
        config = store.set_model(prompt_for_model(config.provider, current=config.model))
    console.print(f"[green]Active provider:[/green] {config.provider} ({config.model})")
    if not store.read_api_key(provider=config.provider):
        console.print(
            "[yellow]No API key is saved for this provider. "
            "Run `devpilot auth login` before using chat.[/yellow]"
        )
    return 0


def cmd_auth_logout(args: argparse.Namespace, settings: Settings) -> int:
    LocalConfigStore().clear_api_key()
    console.print("[green]API key removed.[/green]")
    return 0


def cmd_auth_providers(args: argparse.Namespace, settings: Settings) -> int:
    print_header("Supported providers")
    table = Table(box=UI_BOX)
    table.add_column("#", justify="right")
    table.add_column("Provider", style="bold")
    table.add_column("Default model")
    table.add_column("Recommended models")
    for index, (provider, model) in enumerate(SUPPORTED_PROVIDERS.items(), start=1):
        table.add_row(str(index), provider, model, ", ".join(RECOMMENDED_MODELS[provider]))
    console.print(table)
    return 0


def cmd_auth_test(args: argparse.Namespace, settings: Settings) -> int:
    get_settings.cache_clear()
    active_settings = get_settings()
    print_header("DevPilot auth test")
    if not active_settings.llm_api_key:
        console.print(
            Panel(
                "No API key is configured for the active provider. Run `devpilot auth login`.",
                title="Auth test failed",
                border_style="red",
                box=UI_BOX,
            )
        )
        return 1

    with console.status("[cyan]Calling active AI provider...[/cyan]", spinner="dots"):
        runtime = LLMRuntime(
            settings=active_settings,
            retries=0,
            total_tokens_limit=1_000,
        )
        response = asyncio.run(
            runtime.run_structured(
                agent_name="AuthProbeAgent",
                output_type=AuthProbeOutput,
                instructions=(
                    "Return a short structured confirmation message. "
                    "Do not include secrets or credentials."
                ),
                prompt="Reply with exactly: DevPilot provider test passed.",
                fallback_factory=lambda exc: AuthProbeOutput(message=str(exc)),
            )
        )

    if response.metadata.fallback_used:
        console.print(
            Panel(
                (
                    f"Provider: {active_settings.llm_provider}\n"
                    f"Model: {active_settings.llm_model}\n\n"
                    f"Error:\n{response.output.message}"
                ),
                title="Auth test failed",
                border_style="red",
                box=UI_BOX,
            )
        )
        return 1

    console.print(
        Panel(
            (
                "[green]Provider call succeeded.[/green]\n"
                f"Provider: {active_settings.llm_provider}\n"
                f"Model: {active_settings.llm_model}\n"
                f"Response: {response.output.message}\n"
                f"Latency: {response.metadata.latency_ms} ms"
            ),
            title="Auth test passed",
            border_style="green",
            box=UI_BOX,
        )
    )
    return 0


def cmd_auth_help(args: argparse.Namespace, settings: Settings) -> int:
    print("Usage: devpilot auth <login|status|switch|logout|providers|test>")
    return 0


def cmd_analyze(args: argparse.Namespace, settings: Settings) -> int:
    path = Path(args.path).resolve()
    with console.status("[cyan]Analyzing repository...[/cyan]", spinner="dots"):
        project_info = analyze_path(path, settings)
    print_project_info(project_info)
    return 0


def cmd_run(args: argparse.Namespace, settings: Settings) -> int:
    path = resolve_cli_repository_path(args.path, settings)
    if not path.exists():
        raise SystemExit(f"Repository path does not exist: {path}")
    print_header("DevPilot run")
    console.print(f"Repository: {path}")
    with console.status("[cyan]Detecting runnable services...[/cyan]", spinner="dots"):
        project_info = analyze_path(path, settings)
        request = SetupWorkflowRequest(
            repository_url=repository_url_for_existing_path(path, settings),
            workspace_root=path.parent,
        )
        execution_plan = SetupStrategyEngine().execution_plan(request, path, project_info)
    print_execution_plan(execution_plan)
    if not execution_plan.service_plans:
        console.print(
            Panel(
                "No runnable services were detected for this repository.",
                border_style="yellow",
                box=UI_BOX,
            )
        )
        return 1
    selected_plans = choose_service_plans(args, execution_plan, execution_plan.service_plans)
    if not selected_plans:
        console.print("[yellow]No services selected.[/yellow]")
        return 0
    service_manager = ServiceManager()
    started_services = []
    for plan in sort_service_plans(selected_plans):
        service = service_manager.launch(plan, repository_path=path)
        console.print(
            f"[green]Started[/green] {plan.service_role or 'service'} in a new terminal "
            f"(pid {service.pid})."
        )
        checked = service_manager.wait_until_healthy(service)
        started_services.append(checked)
        if checked.health == "healthy":
            console.print(f"[green]Healthy[/green] {checked.role}: {checked.expected_url}")
        elif checked.status == "failed":
            console.print(f"[red]Startup failed[/red] {checked.role}.")
            if checked.log_path.exists():
                render_log_diagnostics(
                    checked.log_path.read_text(encoding="utf-8", errors="replace")
                )
        else:
            console.print(f"[yellow]Started[/yellow] {checked.role}; health is {checked.health}.")
    render_runtime_summary(started_services)
    return 0


def cmd_explain(args: argparse.Namespace, settings: Settings) -> int:
    path = resolve_cli_repository_path(args.path, settings)
    with console.status("[cyan]Reading repository structure...[/cyan]", spinner="dots"):
        project_info = analyze_path(path, settings)
    print_header("Repository explanation")
    tree = Tree(f"[bold]{project_info.root_path}[/bold]")
    tree.add(f"Languages: {names(project_info.languages)}")
    tree.add(f"Frameworks: {names(project_info.frameworks)}")
    tree.add(f"Managers: {names(project_info.package_managers)}")
    entrypoints = ", ".join(item.as_posix() for item in project_info.entrypoint_files)
    tree.add(f"Entrypoints: {entrypoints or 'none'}")
    tree.add(f"Required tools: {', '.join(required_executables(path, project_info))}")
    console.print(tree)
    return 0


def cmd_chat(args: argparse.Namespace, settings: Settings) -> int:
    path = resolve_cli_repository_path(args.path, settings)
    print_header("DevPilot chat")
    print(f"Repository: {path}")
    print("Ask questions about this repository. Type `exit` to quit.")
    if not settings.llm_api_key:
        console.print(
            "[yellow]AI provider key is not configured. "
            "Deterministic repository answers still work; "
            "run `devpilot auth login` for deeper explanations.[/yellow]"
        )
    service = RepositoryIntelligenceService()
    while True:
        try:
            question = input("> ").strip()
        except EOFError:
            console.print("\n[yellow]Chat input closed.[/yellow]")
            return 0
        if question.lower() in {"exit", "quit", ":q"}:
            return 0
        if not question:
            continue
        try:
            answer = asyncio.run(
                service.answer_question(
                    RepositoryQuestionInput(repository_path=path, question=question, top_k=6)
                )
            )
        except Exception as exc:
            render_ai_chat_error(exc)
            continue
        answer_text = answer.answer.strip()
        if not answer_text:
            render_ai_chat_error(RuntimeError("The active provider returned an empty answer."))
            continue
        if answer_text.lower().startswith("repository answer unavailable"):
            render_ai_chat_error(RuntimeError(answer_text))
            continue
        console.print()
        console.print(Markdown(answer_text))
        if answer.citations:
            sources = ", ".join(citation.path.as_posix() for citation in answer.citations[:3])
            console.print(f"[dim]Sources: {sources}[/dim]")
        console.print()


def cmd_ps(args: argparse.Namespace, settings: Settings) -> int:
    processes = ServiceManager().list()
    if not processes:
        console.print(
            Panel("No DevPilot-managed services are registered.", border_style="yellow", box=UI_BOX)
        )
        return 0
    print_header("DevPilot services")
    table = Table(box=UI_BOX)
    table.add_column("Service", style="bold")
    table.add_column("Status")
    table.add_column("Health")
    table.add_column("PID")
    table.add_column("Port")
    table.add_column("URL")
    table.add_column("Logs", overflow="fold")
    for process in processes:
        table.add_row(
            process.role,
            status_label(process.status),
            status_label(process.health),
            str(process.pid),
            str(process.port or "-"),
            process.expected_url or "-",
            str(process.log_path),
        )
    console.print(table)
    return 0


def cmd_attach(args: argparse.Namespace, settings: Settings) -> int:
    console.print("[bold cyan]Reconnected to DevPilot runtime.[/bold cyan]")
    return cmd_ps(args, settings)


def cmd_stop(args: argparse.Namespace, settings: Settings) -> int:
    stopped = ServiceManager().stop(role=args.service)
    if not stopped:
        console.print(
            Panel("No matching DevPilot-managed services found.", border_style="yellow", box=UI_BOX)
        )
        return 0
    for process in stopped:
        console.print(f"[green]Stopped[/green] {process.role} pid={process.pid}")
    return 0


def cmd_restart(args: argparse.Namespace, settings: Settings) -> int:
    service = ServiceManager().restart(role=args.service)
    if service is None:
        console.print(
            Panel("No matching DevPilot-managed service found.", border_style="yellow", box=UI_BOX)
        )
        return 0
    checked = ServiceManager().wait_until_healthy(service)
    console.print(
        f"[green]Restarted[/green] {checked.role} pid={checked.pid} "
        f"health={checked.health} url={checked.expected_url or '-'}"
    )
    return 0


def cmd_logs(args: argparse.Namespace, settings: Settings) -> int:
    service_log_path = ServiceManager().latest_log_path(args.service)
    if service_log_path and service_log_path.exists():
        print_header(f"{args.service or 'latest service'} logs")
        log_text = service_log_path.read_text(encoding="utf-8", errors="ignore")[-8000:]
        render_log_text(log_text)
        render_log_diagnostics(log_text)
        return 0

    history = load_history(settings, limit=1)
    if not history:
        console.print(Panel("No setup logs found.", border_style="yellow", box=UI_BOX))
        return 0
    logs = history[0].result.logs
    for title, value in (
        ("install stdout", logs.install_stdout),
        ("install stderr", logs.install_stderr),
        ("run stdout", logs.run_stdout),
        ("run stderr", logs.run_stderr),
    ):
        if value:
            print_header(title)
            render_log_text(value.strip())
            render_log_diagnostics(value)
    return 0


def cmd_history(args: argparse.Namespace, settings: Settings) -> int:
    history = load_history(settings, limit=20)
    if not history:
        console.print(Panel("No setup history found.", border_style="yellow", box=UI_BOX))
        return 0
    table = Table(box=UI_BOX)
    table.add_column("Run")
    table.add_column("Status")
    table.add_column("Repository", overflow="fold")
    for item in history:
        result = item.result
        table.add_row(item.run_id, status_label(result.status.value), result.repository_url)
    console.print(table)
    return 0


def cmd_config(args: argparse.Namespace, settings: Settings) -> int:
    print_header("DevPilot config")
    config = LocalConfigStore().read_config()
    table = Table(box=UI_BOX)
    table.add_column("Key", style="bold")
    table.add_column("Value", overflow="fold")
    table.add_row("environment", settings.environment)
    table.add_row("workspace_root", str(Path(settings.runtime_workspace_root).resolve()))
    table.add_row("database_url", settings.database_url)
    table.add_row("chroma_path", str(Path(settings.chroma_path).resolve()))
    table.add_row("llm_provider", settings.llm_provider)
    table.add_row("llm_model", str(settings.llm_model))
    table.add_row("api_key", "configured" if settings.llm_api_key else "not configured")
    table.add_row("splash", "on" if config.splash_enabled else "off")
    console.print(table)
    return 0


def cmd_config_splash(args: argparse.Namespace, settings: Settings) -> int:
    value = args.value.lower()
    if value not in {"on", "off"}:
        raise SystemExit("Usage: devpilot config splash <on|off>")
    config = LocalConfigStore().set_splash(value == "on")
    console.print(f"[green]Splash is now {'on' if config.splash_enabled else 'off'}.[/green]")
    return 0


def cmd_version(args: argparse.Namespace, settings: Settings) -> int:
    console.print(__version__)
    return 0


def cmd_update(args: argparse.Namespace, settings: Settings) -> int:
    console.print(
        Panel(
            "DevPilot is installed from this local source tree.\n\n"
            "Update with your normal project workflow, then reinstall the CLI if needed:\n\n"
            "[bold]git pull[/bold]\n[bold]python -m pip install -e .[/bold]",
            title="Update",
            border_style="cyan",
        )
    )
    return 0


def cmd_about(args: argparse.Namespace, settings: Settings) -> int:
    render_splash(settings)
    providers = ", ".join(SUPPORTED_PROVIDERS)
    console.print(
        Panel(
            Markdown(
                f"""
**Installed Providers:** {providers}

**Useful Links**

- GitHub: https://github.com/aarjjun
- LinkedIn: https://www.linkedin.com/in/arjunanoop/
- Website: https://imarjunofficial.onrender.com/

**Version:** {settings.app_version}
"""
            ),
            border_style="cyan",
            box=UI_BOX,
        )
    )
    return 0


def cmd_help(args: argparse.Namespace, settings: Settings) -> int:
    build_parser().print_help()
    return 0


def maybe_create_python_venv(
    *,
    args: argparse.Namespace,
    repository_path: Path,
    project_info: ProjectInfo,
    terminal_tool: TerminalTool,
) -> Path | None:
    if not any(language.name == "Python" for language in project_info.languages):
        return None
    venv_path = repository_path / ".venv"
    if venv_path.exists():
        print("[OK] python environment: Existing .venv detected.")
        return python_executable_for_venv(venv_path)
    if not args.yes and not ask_yes_no(
        "Would you like DevPilot to create an isolated virtual environment for this project?",
        default=True,
    ):
        print("[OK] python environment: Using current Python installation.")
        return None
    print("[..] python environment: Creating .venv")
    result = terminal_tool.run(
        TerminalCommand(
            args=["python", "-m", "venv", ".venv"],
            cwd=repository_path,
            timeout_seconds=120,
        )
    )
    if not result.succeeded:
        raise SystemExit(f"Could not create virtual environment: {result.stderr or result.stdout}")
    print("[OK] python environment: .venv created.")
    (repository_path / ".devpilot.json").write_text(
        '{\n  "python_environment": ".venv"\n}\n',
        encoding="utf-8",
    )
    return python_executable_for_venv(venv_path)


def maybe_isolate_postcss_config(repository_path: Path) -> Path | None:
    if not is_vite_tailwind_project(repository_path):
        return None
    local_configs = [
        repository_path / "postcss.config.js",
        repository_path / "postcss.config.cjs",
        repository_path / "postcss.config.mjs",
        repository_path / ".postcssrc",
        repository_path / ".postcssrc.json",
    ]
    if any(path.exists() for path in local_configs):
        return None
    parent_config = first_parent_postcss_config(repository_path)
    if parent_config is None:
        return None
    target = repository_path / "postcss.config.js"
    target.write_text("export default {};\n", encoding="utf-8")
    return target


def maybe_prepare_env_files(
    args: argparse.Namespace,
    repository_path: Path,
    service_plans: list[CommandPlan],
) -> list[Path]:
    requirements = discover_env_requirements(repository_path, service_plans)
    pending = [
        (directory, variables)
        for directory, variables in requirements.items()
        if variables and not (directory / ".env").exists()
    ]
    if not pending:
        return []
    console.print()
    table = Table(title="Environment files", box=UI_BOX)
    table.add_column("Location", overflow="fold")
    table.add_column("Variables", overflow="fold")
    for directory, variables in pending:
        table.add_row(str(directory / ".env"), ", ".join(variables))
    console.print(table)
    console.print(
        "[yellow]DevPilot can create local .env files with safe placeholders. "
        "Real secrets must be filled in by you.[/yellow]"
    )
    if not args.yes and not ask_yes_no("Create missing .env files now?", default=True):
        console.print(
            "[yellow]Skipped .env creation. Startup may fail until env vars are set.[/yellow]"
        )
        return []
    written: list[Path] = []
    for directory, variables in pending:
        env_path = directory / ".env"
        env_path.write_text(render_env_file(variables), encoding="utf-8")
        written.append(env_path)
    return written


def discover_env_requirements(
    repository_path: Path,
    service_plans: list[CommandPlan],
) -> dict[Path, list[str]]:
    directories = {repository_path}
    directories.update(plan.cwd for plan in service_plans)
    requirements: dict[Path, list[str]] = {}
    for directory in sorted(directories):
        if not is_inside_repository(repository_path, directory):
            continue
        variables = set(template_env_variables(directory))
        variables.update(inferred_env_variables(directory))
        if variables:
            requirements[directory] = sorted(variables)
    return requirements


def template_env_variables(directory: Path) -> set[str]:
    variables: set[str] = set()
    for name in (
        ".env.example",
        ".env.sample",
        ".env.template",
        ".env.local.example",
        "env.example",
    ):
        path = directory / name
        if not path.exists() or not path.is_file():
            continue
        variables.update(parse_env_template(path))
    return variables


def parse_env_template(path: Path) -> set[str]:
    variables: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped.removeprefix("export ").strip()
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=", stripped)
        if match:
            variables.add(match.group(1))
    return variables


def inferred_env_variables(directory: Path) -> set[str]:
    variables: set[str] = set()
    patterns = (
        re.compile(r"process\.env\.([A-Za-z_][A-Za-z0-9_]*)"),
        re.compile(r"import\.meta\.env\.([A-Za-z_][A-Za-z0-9_]*)"),
        re.compile(r"os\.getenv\(\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]"),
        re.compile(r"getenv\(\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]"),
    )
    for path in directory.rglob("*"):
        if not should_scan_for_env_reference(directory, path):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in patterns:
            variables.update(pattern.findall(text))
    return {variable for variable in variables if not variable.startswith("NODE_")}


def should_scan_for_env_reference(root: Path, path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        relative = path.relative_to(root)
    except ValueError:
        return False
    ignored = {
        ".git",
        ".venv",
        "node_modules",
        "dist",
        "build",
        ".next",
        "coverage",
        "__pycache__",
        ".cache",
    }
    if any(part in ignored for part in relative.parts):
        return False
    if path.name == ".env":
        return False
    if path.suffix.lower() not in {
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        ".py",
        ".toml",
        ".json",
        ".yaml",
        ".yml",
        ".md",
    }:
        return False
    try:
        return path.stat().st_size <= 200_000
    except OSError:
        return False


def render_env_file(variables: list[str]) -> str:
    lines = [
        "# Created by DevPilot.",
        "# Fill in real secret values before using production services.",
        "",
    ]
    for variable in variables:
        lines.append(f"{variable}={placeholder_for_env_var(variable)}")
    return "\n".join(lines) + "\n"


def placeholder_for_env_var(variable: str) -> str:
    upper = variable.upper()
    if upper in {"PORT", "VITE_PORT"}:
        return "3000"
    if upper.startswith("VITE_") and upper.endswith("_URL"):
        return "http://localhost:8000"
    if upper.endswith("_URL") or upper.endswith("_URI"):
        return "TODO_SET_LOCAL_URL"
    if any(token in upper for token in ("SECRET", "KEY", "TOKEN", "PASSWORD")):
        return "TODO_SET_SECRET"
    return "TODO"


def is_inside_repository(repository_path: Path, directory: Path) -> bool:
    try:
        directory.resolve().relative_to(repository_path.resolve())
        return True
    except ValueError:
        return False


def is_vite_tailwind_project(repository_path: Path) -> bool:
    package_json = repository_path / "package.json"
    if not package_json.exists():
        return False
    content = package_json.read_text(encoding="utf-8", errors="ignore").lower()
    return "vite" in content and ("tailwindcss" in content or "@tailwindcss/vite" in content)


def first_parent_postcss_config(repository_path: Path) -> Path | None:
    names = (
        "postcss.config.js",
        "postcss.config.cjs",
        "postcss.config.mjs",
        ".postcssrc",
        ".postcssrc.json",
    )
    for parent in repository_path.resolve().parents:
        for name in names:
            candidate = parent / name
            if candidate.exists():
                return candidate
    return None


def maybe_quarantine_parent_js_config_poison(
    args: argparse.Namespace,
    repository_path: Path,
) -> list[tuple[Path, Path]]:
    poison_paths = parent_js_config_poison_paths(repository_path)
    if not poison_paths:
        return []
    console.print(
        Panel(
            "\n".join(str(path) for path in poison_paths),
            title="Invalid Parent Tooling Config Detected",
            border_style="yellow",
            box=UI_BOX,
        )
    )
    console.print(
        "[yellow]These files are outside the cloned repository, but Vite/esbuild can "
        "discover them while searching parent directories and crash the dev server.[/yellow]"
    )
    if not args.yes and not ask_yes_no(
        "Move these invalid parent config files to DevPilot quarantine?",
        default=True,
    ):
        console.print(
            "[yellow]Continuing without quarantine. The frontend may fail during startup.[/yellow]"
        )
        return []
    quarantine_dir = LocalConfigStore().root / "quarantine" / "parent-config"
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    for path in poison_paths:
        target = quarantine_dir / f"{uuid4().hex}-{path.name}"
        path.replace(target)
        moved.append((path, target))
    return moved


def parent_js_config_poison_paths(repository_path: Path) -> list[Path]:
    names = (
        "package.json",
        "tsconfig.json",
        "jsconfig.json",
        "postcss.config.js",
        "postcss.config.cjs",
        "postcss.config.mjs",
        ".postcssrc",
        ".postcssrc.json",
    )
    home = Path.home().resolve()
    poisons: list[Path] = []
    for parent in repository_path.resolve().parents:
        for name in names:
            candidate = parent / name
            if (
                candidate.exists()
                and candidate.is_file()
                and is_invalid_parent_js_config(candidate)
            ):
                poisons.append(candidate)
        if parent == home:
            break
    return poisons


def is_invalid_parent_js_config(path: Path) -> bool:
    content = path.read_text(encoding="utf-8", errors="ignore").strip()
    if not content:
        return True
    if path.name in {"package.json", "tsconfig.json", "jsconfig.json", ".postcssrc.json"}:
        try:
            json.loads(content)
            return False
        except json.JSONDecodeError:
            return True
    if path.name == ".postcssrc":
        try:
            json.loads(content)
            return False
        except json.JSONDecodeError:
            return True
    return False


def rewrite_python_plan_for_venv(plan: CommandPlan, python_path: Path | None) -> CommandPlan:
    if python_path is None or not plan.args:
        return plan
    if plan.args[0].lower() not in {"python", "python3", "py"}:
        return plan
    return plan.model_copy(update={"args": [str(python_path), *plan.args[1:]]})


def python_executable_for_venv(venv_path: Path) -> Path:
    if sys.platform == "win32":
        return venv_path / "Scripts" / "python.exe"
    return venv_path / "bin" / "python"


def should_confirm_database_start(args: argparse.Namespace, plan: SetupExecutionPlan) -> bool:
    if args.yes:
        return True
    required = [database.name for database in plan.databases if database.requires_service]
    if not required:
        return True
    print()
    print("This project requires: " + ", ".join(required))
    if plan.docker_supported:
        print("DevPilot will start required services with Docker Compose.")
    else:
        print("Docker Compose was not detected. You may need to start these manually.")
    return ask_yes_no("Start required services?", default=True)


def choose_service_plans(
    args: argparse.Namespace,
    execution_plan: SetupExecutionPlan,
    service_plans: list[CommandPlan],
) -> list[CommandPlan]:
    if args.yes:
        return service_plans
    print_start_application_plan(execution_plan, service_plans)
    if not ask_yes_no("Would you like me to start the detected services?", default=True):
        return []
    if len(service_plans) == 1:
        return service_plans
    console.print("Choose services to start. Press Enter for all.")
    for index, plan in enumerate(sort_service_plans(service_plans), start=1):
        console.print(f"{index}. {plan.service_role or plan.service_name or plan.args[0]}")
    selected = Prompt.ask("Services", default="all").strip().lower()
    if selected in {"all", "a", "*"}:
        return service_plans
    indexes = {
        int(value)
        for value in re.split(r"[,\\s]+", selected)
        if value.isdigit() and 1 <= int(value) <= len(service_plans)
    }
    ordered = sort_service_plans(service_plans)
    return [plan for index, plan in enumerate(ordered, start=1) if index in indexes]


def print_start_application_plan(
    execution_plan: SetupExecutionPlan,
    service_plans: list[CommandPlan],
) -> None:
    table = Table(title="Execution Plan", box=UI_BOX)
    table.add_column("Order", justify="right")
    table.add_column("Service", style="bold")
    table.add_column("Command")
    table.add_column("Health")
    for index, plan in enumerate(sort_service_plans(service_plans), start=1):
        table.add_row(
            str(index),
            plan.service_role or plan.service_name or plan.args[0],
            " ".join(plan.args),
            plan.expected_url or "process",
        )
    console.print(
        Panel(
            f"Repository: {execution_plan.repository_path.name}\n"
            f"Detected Stack: {execution_plan.stack_summary}",
            title="Runtime Startup",
            border_style="cyan",
            box=UI_BOX,
        )
    )
    console.print(table)


def sort_service_plans(service_plans: list[CommandPlan]) -> list[CommandPlan]:
    order = {"database": 0, "backend": 1, "worker": 2, "queue": 3, "frontend": 4}
    return sorted(service_plans, key=lambda item: order.get(item.service_role or "", 50))


def should_confirm_service_start(args: argparse.Namespace, plan: CommandPlan) -> bool:
    if args.yes:
        return True
    role = plan.service_role or "service"
    if role == "frontend":
        return ask_yes_no("Would you like me to start the development server now?", default=True)
    if role == "backend":
        return ask_yes_no("Start backend now?", default=True)
    return ask_yes_no(f"Start {role} now?", default=True)


def ask_yes_no(question: str, *, default: bool) -> bool:
    return Confirm.ask(question, default=default)


def join_logs(existing: str | None, new: str) -> str | None:
    if not new:
        return existing
    return f"{existing.rstrip()}\n{new}" if existing else new


def failed_setup_result(
    *,
    request: SetupWorkflowRequest,
    clone_result,
    project_info: ProjectInfo,
    environment: EnvironmentCheckResult,
    execution_plan: SetupExecutionPlan,
    logs: CapturedLogs,
    error: str,
) -> SetupWorkflowResult:
    return SetupWorkflowResult(
        status=WorkflowStatus.FAILED,
        repository_url=request.repository_url,
        repository_path=clone_result.destination,
        commit_sha=clone_result.commit_sha,
        project_info=project_info,
        environment=environment,
        execution_plan=execution_plan,
        logs=logs,
        error=error,
    )


def resolve_cli_repository_path(path_value: str | None, settings: Settings) -> Path:
    if path_value:
        return Path(path_value).resolve()
    history = load_history(settings, limit=1)
    if history and history[0].result.repository_path:
        return history[0].result.repository_path.resolve()
    raise SystemExit("No repository path provided and no setup history was found.")


def repository_url_for_existing_path(path: Path, settings: Settings) -> str:
    for item in load_history(settings, limit=50):
        if item.result.repository_path and item.result.repository_path.resolve() == path.resolve():
            return item.result.repository_url
    return f"file:///{path.as_posix()}"


def analyze_path(path: Path, settings: Settings) -> ProjectInfo:
    if not path.exists() or not path.is_dir():
        raise SystemExit(f"Repository path does not exist: {path}")
    policy = _security_policy(settings)
    return RepositoryAgent(
        file_system_tool=FileSystemTool(workspace_root=path, security_policy=policy)
    ).analyze()


def render_runtime_summary(services) -> None:
    table = Table(title="Running Services", box=UI_BOX)
    table.add_column("Service", style="bold")
    table.add_column("Status")
    table.add_column("Health")
    table.add_column("URL")
    table.add_column("PID")
    for service in services:
        table.add_row(
            service.role,
            status_label(service.status),
            status_label(service.health),
            service.expected_url or "-",
            str(service.pid),
        )
    console.print(table)
    console.print(
        Panel(
            "Main DevPilot is free. You can now run `devpilot chat`, `devpilot logs`, "
            "`devpilot ps`, or `devpilot stop` from any terminal.",
            border_style="cyan",
            box=UI_BOX,
        )
    )


def print_phase(name: WorkflowStepName, status: str, message: str | None) -> None:
    label = name.value.replace("_", " ")
    if status == "running":
        hint = PHASE_HINTS.get(name, "Working...")
        console.print(f"[cyan]...[/cyan] [bold]{label}[/bold] [dim]{hint}[/dim]")
        return
    marker = "[green]OK[/green]" if status in {"succeeded", "skipped"} else "[red]FAIL[/red]"
    console.print(f"{marker} [bold]{label}[/bold] [dim]{message or status}[/dim]")


def print_project_info(project_info: ProjectInfo) -> None:
    print_header("Repository analysis")
    table = Table(box=UI_BOX)
    table.add_column("Signal", style="bold cyan")
    table.add_column("Detected")
    table.add_row("Root", str(project_info.root_path))
    table.add_row("Languages", names(project_info.languages))
    table.add_row("Frameworks", names(project_info.frameworks))
    table.add_row("Package Managers", names(project_info.package_managers))
    table.add_row("Build", names(project_info.build_systems))
    table.add_row("Docker", "yes" if project_info.docker.supported else "no")
    table.add_row("CI/CD", names(project_info.cicd.providers))
    console.print(table)


def print_execution_plan(plan: SetupExecutionPlan) -> None:
    print_header("Execution plan")
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold cyan")
    summary.add_column()
    summary.add_row("Stack", plan.stack_summary)
    summary.add_row("Backend", "yes" if plan.has_backend else "no")
    summary.add_row("Frontend", "yes" if plan.has_frontend else "no")
    summary.add_row("Monorepo", "yes" if plan.is_monorepo else "no")
    summary.add_row("Databases", ", ".join(database.name for database in plan.databases) or "none")
    summary.add_row("Docker", "yes" if plan.docker_supported else "no")
    console.print(Panel(summary, border_style="blue", box=UI_BOX))
    if plan.install_plans:
        install_table = Table(title="Install", box=UI_BOX)
        install_table.add_column("Command", style="bold")
        install_table.add_column("Reason")
        for item in plan.install_plans:
            install_table.add_row(" ".join(item.args), item.reason)
        console.print(install_table)
    if plan.service_plans:
        service_table = Table(title="Services", box=UI_BOX)
        service_table.add_column("Role", style="bold")
        service_table.add_column("Command")
        service_table.add_column("Expected URL")
        for item in plan.service_plans:
            label = item.service_role or "service"
            service_table.add_row(label, " ".join(item.args), item.expected_url or "")
        console.print(service_table)
    for note in plan.notes:
        console.print(f"[yellow]Note:[/yellow] {note}")


def write_setup_report(result: SetupWorkflowResult) -> Path | None:
    if result.repository_path is None:
        return None
    report_path = result.repository_path / "DEVPILOT_SETUP_REPORT.md"
    lines = [
        "# DevPilot Setup Report",
        "",
        f"- Status: {result.status.value}",
        f"- Repository: {result.repository_url}",
        f"- Local path: {result.repository_path}",
        f"- Commit: {result.commit_sha or 'unknown'}",
        "",
        "## Detected Project",
        "",
    ]
    if result.project_info is not None:
        lines.extend(
            [
                f"- Languages: {names(result.project_info.languages)}",
                f"- Frameworks: {names(result.project_info.frameworks)}",
                f"- Package managers: {names(result.project_info.package_managers)}",
                f"- Build systems: {names(result.project_info.build_systems)}",
                f"- Docker: {'yes' if result.project_info.docker.supported else 'no'}",
            ]
        )
    else:
        lines.append("- Project analysis was not completed.")

    lines.extend(["", "## Workflow Steps", ""])
    for step in result.steps:
        lines.append(f"- {step.name.value}: {step.status.value} - {step.message}")
        if step.command:
            lines.append(f"  - Command: `{' '.join(step.command.args)}`")

    if result.error:
        lines.extend(["", "## Error", "", result.error])

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def write_developer_guide(
    result: SetupWorkflowResult,
    plan: SetupExecutionPlan,
    services,
) -> Path:
    if result.repository_path is None:
        raise ValueError("Cannot write guide without repository path.")
    guide_path = result.repository_path / "DEVELOPER_GUIDE.md"
    lines = [
        "# Developer Guide",
        "",
        "Generated by DevPilot from deterministic repository analysis.",
        "",
        "## Repository Type",
        "",
        plan.stack_summary,
        "",
        "## Detected Stack",
        "",
        f"- Languages: {', '.join(plan.languages) or 'none'}",
        f"- Frameworks: {', '.join(plan.frameworks) or 'none'}",
        f"- Package managers: {', '.join(plan.package_managers) or 'none'}",
        f"- Backend: {'yes' if plan.has_backend else 'no'}",
        f"- Frontend: {'yes' if plan.has_frontend else 'no'}",
        f"- Monorepo: {'yes' if plan.is_monorepo else 'no'}",
        f"- Docker: {'yes' if plan.docker_supported else 'no'}",
        "",
        "## Database",
        "",
    ]
    if plan.databases:
        lines.extend(f"- {database.name} ({database.source})" for database in plan.databases)
    else:
        lines.append("- No database service detected.")
    lines.extend(["", "## Common Commands", ""])
    for command_plan in [*plan.install_plans, *plan.service_plans]:
        lines.append(f"- `{' '.join(command_plan.args)}`")
    lines.extend(["", "## Running Services", ""])
    if services:
        for service in services:
            lines.append(f"- {service.role}: {service.expected_url or 'started'}")
            lines.append(f"  - PID: {service.pid}")
            lines.append(f"  - Logs: `{service.log_path}`")
    else:
        lines.append("- No services were started by DevPilot.")
    lines.extend(
        [
            "",
            "## Useful DevPilot Commands",
            "",
            "- `devpilot ps`",
            "- `devpilot logs`",
            "- `devpilot stop`",
            "- `devpilot chat`",
        ]
    )
    guide_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return guide_path


def database_status(plan: SetupExecutionPlan, services) -> str:
    if not plan.databases:
        return "not required"
    if any(service.role == "database" for service in services):
        return "started"
    return "manual start required"


def render_success_screen(
    *,
    repository_name: str,
    plan: SetupExecutionPlan,
    install_count: int,
    database: str,
    setup_time: float,
    services,
    guide_path: Path,
    report_path: Path | None,
    settings: Settings,
) -> None:
    service_urls = {service.role: service.expected_url for service in services}
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold cyan")
    table.add_column()
    table.add_row("Repository", repository_name)
    table.add_row("Framework", ", ".join(plan.frameworks) or "none")
    table.add_row("Languages", ", ".join(plan.languages) or "none")
    table.add_row("Package Manager", ", ".join(plan.package_managers) or "none")
    table.add_row("Backend URL", service_urls.get("backend") or "not started")
    table.add_row("Frontend URL", service_urls.get("frontend") or "not started")
    table.add_row("Database Status", database)
    table.add_row("Environment", settings.environment)
    table.add_row("Setup Time", f"{setup_time}s")
    table.add_row("Developer Guide", str(guide_path))
    table.add_row("AI Provider", settings.llm_provider)
    table.add_row("Setup Report", str(report_path or "not written"))
    console.print(
        Panel(
            table,
            title="Your development environment is ready.",
            subtitle="You're ready to build.",
            border_style="green",
            box=SUCCESS_BOX,
            padding=(1, 2),
        )
    )
    console.print(
        Panel(
            "Next commands:\n\n"
            "[bold]devpilot chat[/bold]\n"
            "[bold]devpilot logs[/bold]\n"
            "[bold]devpilot doctor[/bold]\n"
            "[bold]devpilot stop[/bold]\n\n"
            "Happy coding!",
            border_style="cyan",
            box=UI_BOX,
        )
    )


def status_label(status: str) -> str:
    normalized = status.lower()
    if normalized in {"ok", "succeeded", "running", "installed"}:
        return f"[green]{status}[/green]"
    if normalized in {"degraded", "missing", "skipped", "warning"}:
        return f"[yellow]{status}[/yellow]"
    if normalized in {"unavailable", "failed", "error"}:
        return f"[red]{status}[/red]"
    return status


def _network_check() -> tuple[str, str]:
    try:
        request = urllib.request.Request(
            "https://github.com",
            headers={"User-Agent": "devpilot-self-test"},
            method="HEAD",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return "ok", f"github.com returned HTTP {response.status}"
    except OSError as exc:
        return "warning", f"network probe failed: {exc}"


def render_log_text(value: str) -> None:
    for line in strip_ansi(value).splitlines():
        line = safe_terminal_text(line)
        lowered = line.lower()
        if "error" in lowered or "failed" in lowered or "traceback" in lowered:
            console.print(line, style="red")
        elif "warn" in lowered:
            console.print(line, style="yellow")
        elif "debug" in lowered:
            console.print(line, style="dim")
        elif "success" in lowered or "ready" in lowered or "local:" in lowered:
            console.print(line, style="green")
        else:
            console.print(line)


def strip_ansi(value: str) -> str:
    cleaned = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", value)
    return (
        cleaned.replace("Ã¢Å¾Å“", "->")
        .replace("âžœ", "->")
        .replace("Ã¢Å“â€", "OK")
        .replace("âœ”", "OK")
        .replace("Ã¢Å“â€“", "FAIL")
        .replace("âœ–", "FAIL")
        .replace("Ã¢â‚¬Â¢", "-")
    )


def safe_terminal_text(value: str) -> str:
    encoding = console.encoding or "utf-8"
    if "utf" in encoding.lower():
        return value
    return value.encode(encoding, errors="replace").decode(encoding, errors="replace")


def render_log_diagnostics(value: str) -> None:
    cleaned = strip_ansi(value)
    lowered = cleaned.lower()
    if "failed to load postcss config" in lowered and "unexpected end of json input" in lowered:
        console.print(
            Panel(
                Markdown(
                    """
**Detected startup issue:** Vite cannot parse the PostCSS configuration.

**Likely cause:** a PostCSS config file in the repository is empty or invalid JSON/JS.

**Suggested fix:** inspect `postcss.config.*` and make it valid.
For Tailwind/Vite projects this is commonly:

```js
export default {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
}
```

After fixing it, restart with `devpilot stop frontend` and run setup again.
"""
                ),
                title="Log diagnosis",
                border_style="yellow",
                box=UI_BOX,
            )
        )


def persist_result(
    settings: Settings,
    request: SetupWorkflowRequest,
    result: SetupWorkflowResult,
) -> None:
    try:
        engine = create_database_engine(settings)
        if settings.database_url.startswith("sqlite"):
            Base.metadata.create_all(engine)
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            service = RepositoryService(session, settings=settings)
            service.record_setup_result(
                run_id=str(uuid4()),
                request=request,
                result=result,
            )
            session.commit()
        engine.dispose()
    except SQLAlchemyError as exc:
        print(f"[WARN] Could not persist setup result: {exc}")


def load_history(settings: Settings, *, limit: int):
    try:
        engine = create_database_engine(settings)
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            history = RepositoryService(session, settings=settings).list_setup_history(limit=limit)
        engine.dispose()
        return history
    except SQLAlchemyError as exc:
        print(f"[WARN] Could not read setup history: {exc}")
        return []


def _security_policy(settings: Settings) -> LocalSecurityPolicy:
    return LocalSecurityPolicy(
        permissions=ToolPermissionSet(settings.tool_permissions),
        audit_logger=SecurityAuditLogger(settings.security_audit_log_path),
    )


def print_header(title: str) -> None:
    console.print(f"\n[bold cyan]{title}[/bold cyan]")


def names(items) -> str:
    return ", ".join(item.name for item in items) or "none"


def prompt_for_provider() -> str:
    providers = list(SUPPORTED_PROVIDERS)
    console.print("[bold]Select provider[/bold]")
    for index, provider in enumerate(providers, start=1):
        console.print(f"{index}. {provider.title()}")
    value = Prompt.ask("Provider").strip().lower()
    if value.isdigit():
        index = int(value)
        if 1 <= index <= len(providers):
            return providers[index - 1]
    if value in SUPPORTED_PROVIDERS:
        return value
    raise SystemExit(f"Unsupported provider: {value}")


def prompt_for_model(provider: str, *, current: str | None = None) -> str:
    models = RECOMMENDED_MODELS.get(provider, [SUPPORTED_PROVIDERS[provider]])
    console.print("[bold]Select model[/bold]")
    for index, model in enumerate(models, start=1):
        marker = " [dim](current)[/dim]" if model == current else ""
        console.print(f"{index}. {model}{marker}")
    console.print(f"{len(models) + 1}. Enter a custom model id")
    value = Prompt.ask("Model", default=current or models[0]).strip()
    if value.isdigit():
        index = int(value)
        if 1 <= index <= len(models):
            return models[index - 1]
        if index == len(models) + 1:
            custom = Prompt.ask("Custom model id").strip()
            if custom:
                return custom
            raise SystemExit("Model id cannot be empty.")
    if value:
        return value
    raise SystemExit("Model id cannot be empty.")


if __name__ == "__main__":
    sys.exit(main())
