from dataclasses import dataclass, field
from pathlib import Path

from devpilot.security.permissions import ToolType
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.exceptions import ToolExecutionError


@dataclass(frozen=True)
class FileInfo:
    """Structured metadata for a filesystem entry."""

    path: Path
    relative_path: Path
    is_file: bool
    is_dir: bool
    size_bytes: int | None


@dataclass(frozen=True)
class DirectoryListing:
    """Structured result for a directory listing."""

    path: Path
    entries: list[FileInfo] = field(default_factory=list)


@dataclass(frozen=True)
class FileReadResult:
    """Structured result for a text file read."""

    path: Path
    content: str
    encoding: str
    size_bytes: int


@dataclass(frozen=True)
class FileWriteResult:
    """Structured result for a text file write."""

    path: Path
    bytes_written: int
    created: bool


class FileSystemTool:
    """Safe filesystem operations scoped to an optional workspace root."""

    def __init__(
        self,
        workspace_root: Path | str | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve() if workspace_root else None
        self._security_policy = security_policy or LocalSecurityPolicy()

    @property
    def workspace_root(self) -> Path | None:
        return self._workspace_root

    def resolve_path(self, path: Path | str) -> Path:
        candidate = Path(path)
        if not candidate.is_absolute():
            if self._workspace_root is None:
                candidate = Path.cwd() / candidate
            else:
                candidate = self._workspace_root / candidate

        resolved = candidate.resolve()
        return self._security_policy.require_workspace_path(resolved, self._workspace_root)

    def exists(self, path: Path | str) -> bool:
        self._security_policy.require_tool(ToolType.FILESYSTEM)
        return self.resolve_path(path).exists()

    def list_directory(self, path: Path | str = ".") -> DirectoryListing:
        self._security_policy.require_tool(ToolType.FILESYSTEM)
        resolved = self.resolve_path(path)
        if not resolved.exists():
            raise ToolExecutionError(f"Directory does not exist: {resolved}")
        if not resolved.is_dir():
            raise ToolExecutionError(f"Path is not a directory: {resolved}")

        entries = [self._to_file_info(entry) for entry in sorted(resolved.iterdir())]
        self._security_policy.audit(
            tool=ToolType.FILESYSTEM,
            operation="list_directory",
            status="succeeded",
            workspace_root=self._workspace_root,
            path=resolved,
            metadata={"entry_count": len(entries)},
        )
        return DirectoryListing(path=resolved, entries=entries)

    def read_text(
        self,
        path: Path | str,
        *,
        encoding: str = "utf-8",
        max_bytes: int = 1_000_000,
    ) -> FileReadResult:
        self._security_policy.require_tool(ToolType.FILESYSTEM)
        resolved = self.resolve_path(path)
        if not resolved.exists():
            raise ToolExecutionError(f"File does not exist: {resolved}")
        if not resolved.is_file():
            raise ToolExecutionError(f"Path is not a file: {resolved}")

        size_bytes = resolved.stat().st_size
        if size_bytes > max_bytes:
            raise ToolExecutionError(f"File exceeds max read size: {resolved}")

        result = FileReadResult(
            path=resolved,
            content=resolved.read_text(encoding=encoding),
            encoding=encoding,
            size_bytes=size_bytes,
        )
        self._security_policy.audit(
            tool=ToolType.FILESYSTEM,
            operation="read_text",
            status="succeeded",
            workspace_root=self._workspace_root,
            path=resolved,
            metadata={"size_bytes": size_bytes},
        )
        return result

    def write_text(
        self,
        path: Path | str,
        content: str,
        *,
        encoding: str = "utf-8",
        overwrite: bool = False,
    ) -> FileWriteResult:
        self._security_policy.require_tool(ToolType.FILESYSTEM)
        resolved = self.resolve_path(path)
        created = not resolved.exists()

        if resolved.exists() and not overwrite:
            raise ToolExecutionError(f"File already exists: {resolved}")
        if resolved.exists() and not resolved.is_file():
            raise ToolExecutionError(f"Path is not a file: {resolved}")

        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding=encoding)
        result = FileWriteResult(
            path=resolved,
            bytes_written=len(content.encode(encoding)),
            created=created,
        )
        self._security_policy.audit(
            tool=ToolType.FILESYSTEM,
            operation="write_text",
            status="succeeded",
            workspace_root=self._workspace_root,
            path=resolved,
            metadata={"bytes_written": result.bytes_written, "created": created},
        )
        return result

    def _to_file_info(self, path: Path) -> FileInfo:
        stat = path.stat()
        relative_path = path.relative_to(self._workspace_root) if self._workspace_root else path
        return FileInfo(
            path=path,
            relative_path=relative_path,
            is_file=path.is_file(),
            is_dir=path.is_dir(),
            size_bytes=stat.st_size if path.is_file() else None,
        )

    @staticmethod
    def _is_relative_to(path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False
