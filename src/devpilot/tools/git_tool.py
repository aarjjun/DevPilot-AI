import re
from dataclasses import dataclass
from pathlib import Path
from re import Pattern
from typing import Any

from devpilot.security.permissions import ToolType
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.tools.exceptions import ToolExecutionError, ToolSecurityError

try:
    from git import Repo as GitRepo
    from git.exc import GitCommandError, InvalidGitRepositoryError
except ImportError:  # pragma: no cover - dependency is declared in pyproject.
    GitRepo = None  # type: ignore[misc,assignment]
    GitCommandError = Exception  # type: ignore[misc,assignment]
    InvalidGitRepositoryError = Exception  # type: ignore[misc,assignment]

Repo: Any = GitRepo


@dataclass(frozen=True)
class GitUrlValidationResult:
    """Structured GitHub URL validation result."""

    url: str
    valid: bool
    normalized_url: str | None = None
    owner: str | None = None
    repository: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class CloneResult:
    """Structured clone result."""

    source_url: str
    destination: Path
    branch: str | None
    commit_sha: str


@dataclass(frozen=True)
class RepositoryInfo:
    """Structured metadata for a local Git repository."""

    path: Path
    remote_url: str | None
    active_branch: str | None
    commit_sha: str
    is_dirty: bool


class GitTool:
    """Git repository operations backed by GitPython."""

    HTTPS_GITHUB_PATTERN: Pattern[str] = re.compile(
        r"^https://github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
    )
    SSH_GITHUB_PATTERN: Pattern[str] = re.compile(
        r"^git@github\.com:(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?$"
    )

    def __init__(
        self,
        workspace_root: Path | str | None = None,
        *,
        security_policy: LocalSecurityPolicy | None = None,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve() if workspace_root else None
        self._security_policy = security_policy or LocalSecurityPolicy()

    def validate_github_url(self, url: str) -> GitUrlValidationResult:
        self._security_policy.require_tool(ToolType.GIT)
        stripped = url.strip()
        match = self.HTTPS_GITHUB_PATTERN.match(stripped) or self.SSH_GITHUB_PATTERN.match(stripped)
        if match is None:
            return GitUrlValidationResult(
                url=url,
                valid=False,
                reason="Only github.com HTTPS or SSH repository URLs are supported.",
            )

        owner = match.group("owner")
        repository = match.group("repo")
        normalized_url = f"https://github.com/{owner}/{repository}.git"
        return GitUrlValidationResult(
            url=url,
            valid=True,
            normalized_url=normalized_url,
            owner=owner,
            repository=repository,
        )

    def clone_repository(
        self,
        url: str,
        destination: Path | str,
        *,
        branch: str | None = None,
        depth: int | None = 1,
    ) -> CloneResult:
        self._security_policy.require_tool(ToolType.GIT)
        self._security_policy.require_tool(ToolType.NETWORK)
        if Repo is None:
            raise ToolExecutionError("GitPython is not installed.")

        validation = self.validate_github_url(url)
        if not validation.valid or validation.normalized_url is None:
            raise ToolSecurityError(validation.reason or "Invalid GitHub repository URL.")

        resolved_destination = self._resolve_path(destination)
        if resolved_destination.exists() and any(resolved_destination.iterdir()):
            raise ToolExecutionError(f"Destination is not empty: {resolved_destination}")

        self._security_policy.audit(
            tool=ToolType.GIT,
            operation="clone.start",
            status="started",
            workspace_root=self._workspace_root,
            command=["git", "clone", validation.normalized_url, str(resolved_destination)],
            path=resolved_destination,
            metadata={"branch": branch, "depth": depth},
        )
        clone_options: list[str] = []
        if depth is not None:
            clone_options.extend(["--depth", str(depth)])

        try:
            repo = Repo.clone_from(
                validation.normalized_url,
                resolved_destination,
                branch=branch,
                multi_options=clone_options,
            )
        except GitCommandError as exc:
            self._security_policy.audit(
                tool=ToolType.GIT,
                operation="clone.finish",
                status="failed",
                workspace_root=self._workspace_root,
                path=resolved_destination,
                message=str(exc),
            )
            raise ToolExecutionError(str(exc)) from exc

        self._security_policy.audit(
            tool=ToolType.GIT,
            operation="clone.finish",
            status="succeeded",
            workspace_root=self._workspace_root,
            path=resolved_destination,
            metadata={"commit_sha": repo.head.commit.hexsha},
        )
        return CloneResult(
            source_url=validation.normalized_url,
            destination=resolved_destination,
            branch=self._active_branch(repo),
            commit_sha=repo.head.commit.hexsha,
        )

    def repository_info(self, path: Path | str) -> RepositoryInfo:
        self._security_policy.require_tool(ToolType.GIT)
        if Repo is None:
            raise ToolExecutionError("GitPython is not installed.")

        resolved_path = self._resolve_path(path)
        try:
            repo = Repo(resolved_path, search_parent_directories=True)
        except InvalidGitRepositoryError as exc:
            raise ToolExecutionError(f"Path is not a Git repository: {resolved_path}") from exc

        remote_url = next(repo.remote().urls, None) if repo.remotes else None
        return RepositoryInfo(
            path=Path(repo.working_tree_dir or resolved_path).resolve(),
            remote_url=remote_url,
            active_branch=self._active_branch(repo),
            commit_sha=repo.head.commit.hexsha,
            is_dirty=repo.is_dirty(untracked_files=True),
        )

    def _resolve_path(self, path: Path | str) -> Path:
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = (self._workspace_root or Path.cwd()) / candidate
        resolved = candidate.resolve()
        return self._security_policy.require_workspace_path(resolved, self._workspace_root)

    @staticmethod
    def _active_branch(repo) -> str | None:
        if repo.head.is_detached:
            return None
        return repo.active_branch.name

    @staticmethod
    def _is_relative_to(path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False
