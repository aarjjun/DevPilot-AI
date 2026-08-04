import sys
from pathlib import Path

import pytest

from devpilot.security.audit import SecurityAuditLogger
from devpilot.security.permissions import ToolPermissionSet
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.exceptions import (
    ToolApprovalRequired,
    ToolExecutionError,
    ToolPermissionError,
    ToolSecurityError,
)
from devpilot.tools.terminal_tool import TerminalCommand, TerminalTool


def test_terminal_tool_returns_structured_result(tmp_path: Path) -> None:
    tool = TerminalTool(
        allowed_executables={Path(sys.executable).name.lower().removesuffix(".exe")},
        workspace_root=tmp_path,
    )

    result = tool.run(TerminalCommand(args=[sys.executable, "--version"], cwd=tmp_path))

    assert result.succeeded
    assert result.exit_code == 0
    assert "Python" in result.stdout or "Python" in result.stderr
    assert result.cwd == tmp_path


def test_terminal_tool_rejects_unallowlisted_executable(tmp_path: Path) -> None:
    tool = TerminalTool(allowed_executables={"python"}, workspace_root=tmp_path)

    with pytest.raises(ToolSecurityError):
        tool.run(TerminalCommand(args=["not-allowed", "--version"], cwd=tmp_path))


def test_terminal_tool_check_raises_on_failure(tmp_path: Path) -> None:
    executable = Path(sys.executable).name.lower().removesuffix(".exe")
    tool = TerminalTool(allowed_executables={executable}, workspace_root=tmp_path)

    with pytest.raises(ToolExecutionError):
        tool.run(
            TerminalCommand(args=[sys.executable, "-c", "raise SystemExit(7)"], cwd=tmp_path),
            check=True,
        )


def test_terminal_tool_requires_approval_for_dangerous_command(tmp_path: Path) -> None:
    tool = TerminalTool(allowed_executables={"git"}, workspace_root=tmp_path)

    with pytest.raises(ToolApprovalRequired):
        tool.run(TerminalCommand(args=["git", "reset", "--hard"], cwd=tmp_path))


def test_terminal_tool_rejects_arbitrary_shell_execution(tmp_path: Path) -> None:
    tool = TerminalTool(allowed_executables={"powershell"}, workspace_root=tmp_path)

    with pytest.raises(ToolApprovalRequired):
        tool.run(TerminalCommand(args=["powershell", "-Command", "echo unsafe"], cwd=tmp_path))


def test_terminal_tool_rejects_disabled_shell_tool(tmp_path: Path) -> None:
    policy = LocalSecurityPolicy(permissions=ToolPermissionSet({"shell": False}))
    tool = TerminalTool(
        allowed_executables={"python"},
        workspace_root=tmp_path,
        security_policy=policy,
    )

    with pytest.raises(ToolPermissionError):
        tool.run(TerminalCommand(args=["python", "--version"], cwd=tmp_path))


def test_terminal_tool_rejects_disabled_docker_tool(tmp_path: Path) -> None:
    policy = LocalSecurityPolicy(permissions=ToolPermissionSet({"docker": False}))
    tool = TerminalTool(
        allowed_executables={"docker"},
        workspace_root=tmp_path,
        security_policy=policy,
    )

    with pytest.raises(ToolPermissionError):
        tool.run(TerminalCommand(args=["docker", "ps"], cwd=tmp_path))


def test_terminal_tool_writes_audit_events(tmp_path: Path) -> None:
    executable = Path(sys.executable).name.lower().removesuffix(".exe")
    audit_log = tmp_path / "audit.jsonl"
    policy = LocalSecurityPolicy(audit_logger=SecurityAuditLogger(audit_log))
    tool = TerminalTool(
        allowed_executables={executable},
        workspace_root=tmp_path,
        security_policy=policy,
    )

    tool.run(TerminalCommand(args=[sys.executable, "--version"], cwd=tmp_path))

    content = audit_log.read_text(encoding="utf-8")
    assert "command.start" in content
    assert "command.finish" in content


def test_terminal_tool_allows_windows_command_shims(tmp_path: Path, monkeypatch) -> None:
    tool = TerminalTool(allowed_executables={"npm"}, workspace_root=tmp_path)
    monkeypatch.setattr(
        "devpilot.tools.terminal_tool.shutil.which",
        lambda executable: "C:\\node\\npm.cmd",
    )

    monkeypatch.setattr(
        "devpilot.tools.terminal_tool.TerminalTool._run_subprocess",
        lambda *args, **kwargs: (0, "10.0.0\n", "", False),
    )

    result = tool.run(TerminalCommand(args=["npm", "--version"], cwd=tmp_path))

    assert result.succeeded
    assert result.args == ["npm", "--version"]
    assert result.stdout == "10.0.0\n"


def test_terminal_tool_returns_structured_result_when_executable_is_missing(
    tmp_path: Path,
    monkeypatch,
) -> None:
    tool = TerminalTool(allowed_executables={"npm"}, workspace_root=tmp_path)
    monkeypatch.setattr("devpilot.tools.terminal_tool.shutil.which", lambda executable: None)

    def fake_run(*args, **kwargs):
        raise FileNotFoundError("[WinError 2] The system cannot find the file specified")

    monkeypatch.setattr("devpilot.tools.terminal_tool.TerminalTool._run_subprocess", fake_run)

    result = tool.run(TerminalCommand(args=["npm", "--version"], cwd=tmp_path))

    assert not result.succeeded
    assert result.exit_code == 127
    assert "[WinError 2]" in result.stderr
