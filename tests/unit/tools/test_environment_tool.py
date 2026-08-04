import sys
from pathlib import Path

from devpilot.tools.environment_tool import EnvironmentTool
from devpilot.tools.terminal_tool import TerminalTool


def test_environment_tool_detects_python(tmp_path: Path) -> None:
    executable = Path(sys.executable).name.lower().removesuffix(".exe")
    terminal_tool = TerminalTool(allowed_executables={executable}, workspace_root=tmp_path)
    tool = EnvironmentTool(terminal_tool=terminal_tool)

    result = tool.check_tool(sys.executable)

    assert result.installed
    assert result.path is not None
    assert result.parsed_version is not None


def test_environment_tool_collects_structured_report(tmp_path: Path) -> None:
    executable = Path(sys.executable).name.lower().removesuffix(".exe")
    terminal_tool = TerminalTool(allowed_executables={executable}, workspace_root=tmp_path)
    tool = EnvironmentTool(terminal_tool=terminal_tool)

    report = tool.collect_report([sys.executable])

    assert report.os_name
    assert report.python_version
    assert len(report.tools) == 1

