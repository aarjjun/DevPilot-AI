import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from devpilot.security.permissions import ToolType
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.exceptions import ToolExecutionError, ToolSecurityError


@dataclass(frozen=True)
class TerminalCommand:
    """Command request for TerminalTool."""

    args: list[str]
    cwd: Path | None = None
    timeout_seconds: float = 120
    env: dict[str, str] | None = None


@dataclass(frozen=True)
class TerminalResult:
    """Structured terminal execution result."""

    args: list[str]
    cwd: Path
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool = False

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class TerminalTool:
    """Controlled command execution with allowlisting, timeout, and structured results."""

    DEFAULT_ALLOWED_EXECUTABLES = frozenset(
        {
            "bun",
            "cargo",
            "docker",
            "docker-compose",
            "dotnet",
            "git",
            "go",
            "gradle",
            "java",
            "mvn",
            "node",
            "npm",
            "pnpm",
            "poetry",
            "py",
            "pip",
            "python",
            "python3",
            "uv",
            "yarn",
        }
    )

    def __init__(
        self,
        *,
        allowed_executables: set[str] | frozenset[str] | None = None,
        workspace_root: Path | str | None = None,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._allowed_executables = allowed_executables or self.DEFAULT_ALLOWED_EXECUTABLES
        self._workspace_root = Path(workspace_root).resolve() if workspace_root else None
        self._security_policy = security_policy or LocalSecurityPolicy()

    def run(self, command: TerminalCommand, *, check: bool = False) -> TerminalResult:
        self._security_policy.require_tool(ToolType.SHELL)
        if not command.args:
            raise ToolExecutionError("Command args cannot be empty.")

        assessment = self._security_policy.assess_command(command.args)
        self._security_policy.require_command_approval(command.args, assessment)
        executable = self._normalized_executable_name(command.args[0])
        if executable in {"docker", "docker-compose"}:
            self._security_policy.require_tool(ToolType.DOCKER)
        if executable not in self._allowed_executables:
            raise ToolSecurityError(f"Executable is not allowlisted: {command.args[0]}")

        cwd = self._resolve_cwd(command.cwd)
        executable_path = self._resolve_executable(command.args[0])
        execution_args = [executable_path, *command.args[1:]]
        start_time = perf_counter()
        self._security_policy.audit(
            tool=ToolType.SHELL,
            operation="command.start",
            status="started",
            risk=assessment.risk.value,
            workspace_root=self._workspace_root,
            command=command.args,
            path=cwd,
            metadata={"reasons": assessment.reasons},
        )

        try:
            exit_code, stdout, stderr, timed_out = self._run_subprocess(
                execution_args,
                cwd=cwd,
                env=command.env,
                timeout_seconds=command.timeout_seconds,
            )
            result = TerminalResult(
                args=command.args,
                cwd=cwd,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=round((perf_counter() - start_time) * 1000, 2),
                timed_out=timed_out,
            )
        except FileNotFoundError as exc:
            result = TerminalResult(
                args=command.args,
                cwd=cwd,
                exit_code=127,
                stdout="",
                stderr=str(exc),
                duration_ms=round((perf_counter() - start_time) * 1000, 2),
            )

        self._security_policy.audit(
            tool=ToolType.SHELL,
            operation="command.finish",
            status="succeeded" if result.succeeded else "failed",
            risk=assessment.risk.value,
            workspace_root=self._workspace_root,
            command=command.args,
            path=cwd,
            metadata={
                "exit_code": result.exit_code,
                "duration_ms": result.duration_ms,
                "timed_out": result.timed_out,
            },
        )

        if check and not result.succeeded:
            raise ToolExecutionError(
                f"Command failed with exit code {result.exit_code}: {' '.join(command.args)}"
            )

        return result

    def _resolve_cwd(self, cwd: Path | None) -> Path:
        resolved = (cwd or self._workspace_root or Path.cwd()).resolve()
        self._security_policy.require_workspace_path(resolved, self._workspace_root)
        if not resolved.exists() or not resolved.is_dir():
            raise ToolExecutionError(f"Working directory does not exist: {resolved}")
        return resolved

    @staticmethod
    def _run_subprocess(
        args: list[str],
        *,
        cwd: Path,
        env: dict[str, str] | None,
        timeout_seconds: float,
    ) -> tuple[int, str, str, bool]:
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        process = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            creationflags=creationflags,
        )
        try:
            stdout, stderr = process.communicate(timeout=timeout_seconds)
            return process.returncode, stdout or "", stderr or "", False
        except subprocess.TimeoutExpired as exc:
            TerminalTool._terminate_process_tree(process)
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout = _ensure_text(exc.stdout)
                stderr = _ensure_text(exc.stderr)
            return -1, stdout or "", stderr or "", True

    @staticmethod
    def _terminate_process_tree(process: subprocess.Popen[str]) -> None:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            return
        process.kill()

    @staticmethod
    def _normalized_executable_name(executable: str) -> str:
        name = Path(executable).name.lower()
        for suffix in (".exe", ".cmd", ".bat"):
            if name.endswith(suffix):
                return name.removesuffix(suffix)
        return name

    @staticmethod
    def _resolve_executable(executable: str) -> str:
        return shutil.which(executable) or executable

    @staticmethod
    def _is_relative_to(path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False


def _ensure_text(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
