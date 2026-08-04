import platform
import re
import shutil
from dataclasses import dataclass, field

from devpilot.security.permissions import ToolType
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.terminal_tool import TerminalCommand, TerminalTool


@dataclass(frozen=True)
class ToolVersion:
    """Detected executable version information."""

    executable: str
    installed: bool
    path: str | None = None
    raw_version: str | None = None
    parsed_version: str | None = None


@dataclass(frozen=True)
class EnvironmentReport:
    """Structured local environment report."""

    os_name: str
    os_version: str
    machine: str
    python_version: str
    tools: list[ToolVersion] = field(default_factory=list)


class EnvironmentTool:
    """Inspect local machine capabilities without making changes."""

    VERSION_FLAGS = ("--version", "-v", "version")

    def __init__(
        self,
        terminal_tool: TerminalTool | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._security_policy = security_policy or LocalSecurityPolicy()
        self._terminal_tool = terminal_tool or TerminalTool(security_policy=self._security_policy)

    def check_tool(self, executable: str) -> ToolVersion:
        self._security_policy.require_tool(ToolType.ENVIRONMENT)
        path = shutil.which(executable)
        if path is None:
            return ToolVersion(executable=executable, installed=False)

        raw_version = self._read_version(executable)
        return ToolVersion(
            executable=executable,
            installed=True,
            path=path,
            raw_version=raw_version,
            parsed_version=self._parse_version(raw_version),
        )

    def collect_report(self, executables: list[str]) -> EnvironmentReport:
        self._security_policy.require_tool(ToolType.ENVIRONMENT)
        return EnvironmentReport(
            os_name=platform.system(),
            os_version=platform.version(),
            machine=platform.machine(),
            python_version=platform.python_version(),
            tools=[self.check_tool(executable) for executable in executables],
        )

    def _read_version(self, executable: str) -> str | None:
        for flag in self.VERSION_FLAGS:
            result = self._terminal_tool.run(
                TerminalCommand(args=[executable, flag], timeout_seconds=10)
            )
            output = (result.stdout or result.stderr).strip()
            if output:
                return output.splitlines()[0]
        return None

    @staticmethod
    def _parse_version(raw_version: str | None) -> str | None:
        if raw_version is None:
            return None

        match = re.search(r"\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?", raw_version)
        if match is None:
            return None
        return match.group(0)
