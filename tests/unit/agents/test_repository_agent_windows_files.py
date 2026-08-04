from pathlib import Path

from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.tools.file_system_tool import FileSystemTool


def test_repository_agent_reads_json_with_utf8_bom(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '\ufeff{"dependencies":{"next":"15.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "page.tsx").write_text("export default function Page() { return null }")

    info = RepositoryAgent(FileSystemTool(workspace_root=tmp_path)).analyze()

    assert [framework.name for framework in info.frameworks] == ["Next.js"]
