from pathlib import Path

import pytest

from devpilot.security.permissions import ToolPermissionSet
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.exceptions import ToolExecutionError, ToolPermissionError, ToolSecurityError
from devpilot.tools.file_system_tool import FileSystemTool


def test_file_system_tool_reads_and_lists_files(tmp_path: Path) -> None:
    tool = FileSystemTool(workspace_root=tmp_path)
    tool.write_text("docs/readme.md", "hello", overwrite=False)

    listing = tool.list_directory("docs")
    read_result = tool.read_text("docs/readme.md")

    assert listing.entries[0].relative_path == Path("docs/readme.md")
    assert read_result.content == "hello"
    assert read_result.size_bytes == 5


def test_file_system_tool_prevents_workspace_escape(tmp_path: Path) -> None:
    tool = FileSystemTool(workspace_root=tmp_path)

    with pytest.raises(ToolSecurityError):
        tool.read_text(tmp_path.parent / "outside.txt")


def test_file_system_tool_refuses_unintentional_overwrite(tmp_path: Path) -> None:
    tool = FileSystemTool(workspace_root=tmp_path)
    tool.write_text("file.txt", "first")

    with pytest.raises(ToolExecutionError):
        tool.write_text("file.txt", "second")


def test_file_system_tool_rejects_disabled_permission(tmp_path: Path) -> None:
    tool = FileSystemTool(
        workspace_root=tmp_path,
        security_policy=LocalSecurityPolicy(
            permissions=ToolPermissionSet({"filesystem": False})
        ),
    )

    with pytest.raises(ToolPermissionError):
        tool.list_directory(".")
