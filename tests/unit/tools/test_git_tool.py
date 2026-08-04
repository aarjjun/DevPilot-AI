from pathlib import Path

import pytest

from devpilot.tools.exceptions import ToolSecurityError
from devpilot.tools.git_tool import GitTool


def test_git_tool_validates_github_https_url() -> None:
    result = GitTool().validate_github_url("https://github.com/openai/codex.git")

    assert result.valid
    assert result.owner == "openai"
    assert result.repository == "codex"
    assert result.normalized_url == "https://github.com/openai/codex.git"


def test_git_tool_validates_github_ssh_url() -> None:
    result = GitTool().validate_github_url("git@github.com:openai/codex.git")

    assert result.valid
    assert result.normalized_url == "https://github.com/openai/codex.git"


def test_git_tool_rejects_non_github_url() -> None:
    result = GitTool().validate_github_url("https://example.com/openai/codex.git")

    assert not result.valid
    assert result.reason is not None


def test_git_tool_prevents_workspace_escape(tmp_path: Path) -> None:
    tool = GitTool(workspace_root=tmp_path)

    with pytest.raises(ToolSecurityError):
        tool.repository_info(tmp_path.parent)

