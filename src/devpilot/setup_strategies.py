import json
from pathlib import Path
from typing import Protocol

from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.setup_workflow import (
    CommandPlan,
    DetectedDatabase,
    SetupExecutionPlan,
    SetupWorkflowRequest,
)


class SetupStrategy(Protocol):
    """Extensible setup strategy contract for a repository ecosystem."""

    name: str

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool: ...

    def required_executables(self, project_info: ProjectInfo) -> set[str]: ...

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None: ...

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None: ...


class NodePackageStrategy:
    name = "node"

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool:
        return (repository_path / "package.json").exists() or any(
            language.name in {"JavaScript", "TypeScript"} for language in project_info.languages
        )

    def required_executables(self, project_info: ProjectInfo) -> set[str]:
        required = {"node"}
        manager = self._preferred_manager(project_info)
        if manager:
            required.add(manager)
        return required

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        manager = self._preferred_manager(project_info)
        if manager is None:
            return None
        if manager == "npm":
            args = (
                ["npm", "ci"]
                if (repository_path / "package-lock.json").exists()
                else ["npm", "install"]
            )
        else:
            args = [manager, "install"]
        return command(args, repository_path, f"Detected {manager} package manager.", request)

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        package_json_path = repository_path / "package.json"
        if not package_json_path.exists():
            return None
        script_name = preferred_package_script(package_json_path)
        if script_name is None:
            return None
        manager = self._preferred_manager(project_info) or "npm"
        role = "frontend" if _project_has_frontend(project_info) else "backend"
        return CommandPlan(
            args=[manager, "run", script_name],
            cwd=repository_path,
            reason=f"Detected package.json script: {script_name}.",
            timeout_seconds=request.run_timeout_seconds,
            service_name=role,
            service_role=role,
            expected_url=_expected_node_url(project_info),
        )

    @staticmethod
    def _preferred_manager(project_info: ProjectInfo) -> str | None:
        manager_names = [manager.name.lower() for manager in project_info.package_managers]
        for manager in ("pnpm", "yarn", "bun", "npm"):
            if manager in manager_names:
                return manager
        return None


class PythonStrategy:
    name = "python"

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool:
        return any(language.name == "Python" for language in project_info.languages) or any(
            (repository_path / manifest).exists()
            for manifest in ("requirements.txt", "pyproject.toml", "setup.py")
        )

    def required_executables(self, project_info: ProjectInfo) -> set[str]:
        manager_names = {manager.name.lower() for manager in project_info.package_managers}
        if "poetry" in manager_names:
            return {"poetry", "python"}
        if "uv" in manager_names:
            return {"uv", "python"}
        return {"python"}

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        manager_names = {manager.name.lower() for manager in project_info.package_managers}
        if "poetry" in manager_names:
            return command(
                ["poetry", "install"],
                repository_path,
                "Detected Poetry project.",
                request,
            )
        if "uv" in manager_names:
            return command(["uv", "sync"], repository_path, "Detected uv project.", request)
        if (repository_path / "requirements.txt").exists():
            return command(
                ["python", "-m", "pip", "install", "-r", "requirements.txt"],
                repository_path,
                "Detected requirements.txt.",
                request,
            )
        return None

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        framework_names = {framework.name.lower() for framework in project_info.frameworks}
        if "fastapi" in framework_names and (repository_path / "app" / "main.py").exists():
            return CommandPlan(
                args=["python", "-m", "uvicorn", "app.main:app", "--reload"],
                cwd=repository_path,
                reason="Detected FastAPI app entrypoint.",
                timeout_seconds=request.run_timeout_seconds,
                service_name="backend",
                service_role="backend",
                expected_url="http://localhost:8000",
            )
        if "flask" in framework_names:
            return CommandPlan(
                args=["python", "-m", "flask", "run"],
                cwd=repository_path,
                reason="Detected Flask project.",
                timeout_seconds=request.run_timeout_seconds,
                service_name="backend",
                service_role="backend",
                expected_url="http://localhost:5000",
            )
        if "django" in framework_names and (repository_path / "manage.py").exists():
            return CommandPlan(
                args=["python", "manage.py", "runserver"],
                cwd=repository_path,
                reason="Detected Django manage.py.",
                timeout_seconds=request.run_timeout_seconds,
                service_name="backend",
                service_role="backend",
                expected_url="http://localhost:8000",
            )
        if any(path.name == "main.py" for path in project_info.entrypoint_files):
            return CommandPlan(
                args=["python", "main.py"],
                cwd=repository_path,
                reason="Detected Python main.py.",
                timeout_seconds=request.run_timeout_seconds,
                service_name="backend",
                service_role="backend",
            )
        return None


class GoStrategy:
    name = "go"

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool:
        return (repository_path / "go.mod").exists() or any(
            language.name == "Go" for language in project_info.languages
        )

    def required_executables(self, project_info: ProjectInfo) -> set[str]:
        return {"go"}

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        return command(["go", "mod", "download"], repository_path, "Detected Go modules.", request)

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        if any(path.name == "main.go" for path in project_info.entrypoint_files):
            return CommandPlan(
                args=["go", "run", "./..."],
                cwd=repository_path,
                reason="Detected Go entrypoint.",
                timeout_seconds=request.run_timeout_seconds,
            )
        return None


class RustStrategy:
    name = "rust"

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool:
        return (repository_path / "Cargo.toml").exists()

    def required_executables(self, project_info: ProjectInfo) -> set[str]:
        return {"cargo"}

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        return command(["cargo", "fetch"], repository_path, "Detected Cargo project.", request)

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        return CommandPlan(
            args=["cargo", "run"],
            cwd=repository_path,
            reason="Detected Cargo project.",
            timeout_seconds=request.run_timeout_seconds,
        )


class DockerStrategy:
    name = "docker"

    def detect(self, repository_path: Path, project_info: ProjectInfo) -> bool:
        return project_info.docker.supported

    def required_executables(self, project_info: ProjectInfo) -> set[str]:
        return {"docker"}

    def install(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        return None

    def run(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        if project_info.docker.compose_files:
            return CommandPlan(
                args=["docker", "compose", "up", "--detach"],
                cwd=repository_path,
                reason="Detected Docker Compose configuration.",
                timeout_seconds=120,
                service_name="database",
                service_role="database",
            )
        return None


class SetupStrategyEngine:
    """Chooses setup actions from registered ecosystem strategies."""

    def __init__(self, strategies: list[SetupStrategy] | None = None) -> None:
        self._strategies = strategies or [
            DockerStrategy(),
            NodePackageStrategy(),
            PythonStrategy(),
            GoStrategy(),
            RustStrategy(),
        ]

    def matching_strategies(
        self,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> list[SetupStrategy]:
        return [
            strategy
            for strategy in self._strategies
            if strategy.detect(repository_path, project_info)
        ]

    def required_executables(self, repository_path: Path, project_info: ProjectInfo) -> list[str]:
        required = {"git"}
        for strategy in self.matching_strategies(repository_path, project_info):
            required.update(strategy.required_executables(project_info))
        return sorted(required)

    def install_plan(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        for strategy in self.matching_strategies(repository_path, project_info):
            plan = strategy.install(request, repository_path, project_info)
            if plan is not None:
                return plan
        return None

    def run_plan(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> CommandPlan | None:
        for strategy in self.matching_strategies(repository_path, project_info):
            plan = strategy.run(request, repository_path, project_info)
            if plan is not None:
                return plan
        return None

    def execution_plan(
        self,
        request: SetupWorkflowRequest,
        repository_path: Path,
        project_info: ProjectInfo,
    ) -> SetupExecutionPlan:
        install_plans = [
            plan
            for strategy in self.matching_strategies(repository_path, project_info)
            if (plan := strategy.install(request, repository_path, project_info)) is not None
        ]
        service_plans = [
            plan
            for strategy in self.matching_strategies(repository_path, project_info)
            if (plan := strategy.run(request, repository_path, project_info)) is not None
        ]
        install_plans.extend(discover_workspace_install_plans(request, repository_path))
        service_plans.extend(discover_workspace_service_plans(request, repository_path))
        databases = detect_databases(repository_path, project_info)
        has_frontend = _project_has_frontend(project_info)
        has_backend = _project_has_backend(project_info) or any(
            plan.service_role == "backend" for plan in service_plans
        )
        docker_supported = project_info.docker.supported
        notes: list[str] = []
        if databases and not docker_supported:
            notes.append("Database dependencies detected, but Docker Compose was not found.")
        if _is_monorepo(repository_path):
            notes.append("Multiple workspace/package manifests detected.")
        stack_parts = [
            *[item.name for item in project_info.frameworks[:3]],
            *[item.name for item in project_info.languages[:2]],
        ]
        return SetupExecutionPlan(
            repository_path=repository_path,
            stack_summary=" + ".join(dict.fromkeys(stack_parts)) or "Unknown project",
            languages=[item.name for item in project_info.languages],
            frameworks=[item.name for item in project_info.frameworks],
            package_managers=[item.name for item in project_info.package_managers],
            has_backend=has_backend,
            has_frontend=has_frontend,
            is_monorepo=_is_monorepo(repository_path),
            docker_supported=docker_supported,
            databases=databases,
            install_plans=_dedupe_plans(install_plans),
            service_plans=_dedupe_plans(service_plans),
            notes=notes,
        )


def preferred_package_script(package_json_path: Path) -> str | None:
    data = json.loads(package_json_path.read_text(encoding="utf-8"))
    scripts = data.get("scripts", {})
    if not isinstance(scripts, dict):
        return None
    for script_name in ("dev", "start", "serve"):
        if script_name in scripts:
            return script_name
    return None


def discover_workspace_install_plans(
    request: SetupWorkflowRequest,
    repository_path: Path,
) -> list[CommandPlan]:
    plans: list[CommandPlan] = []
    for package_json_path in nested_package_json_files(repository_path):
        cwd = package_json_path.parent
        manager = package_manager_for_directory(cwd)
        args = [manager, "ci"] if manager == "npm" and (cwd / "package-lock.json").exists() else [
            manager,
            "install",
        ]
        plans.append(command(args, cwd, f"Detected nested Node project: {cwd.name}.", request))
    for requirements_path in nested_files(repository_path, "requirements.txt"):
        plans.append(
            command(
                ["python", "-m", "pip", "install", "-r", "requirements.txt"],
                requirements_path.parent,
                f"Detected nested Python project: {requirements_path.parent.name}.",
                request,
            )
        )
    return plans


def discover_workspace_service_plans(
    request: SetupWorkflowRequest,
    repository_path: Path,
) -> list[CommandPlan]:
    plans: list[CommandPlan] = []
    for package_json_path in nested_package_json_files(repository_path):
        data = read_package_json(package_json_path)
        script_name = preferred_package_script(package_json_path)
        if script_name is None or data is None:
            continue
        cwd = package_json_path.parent
        manager = package_manager_for_directory(cwd)
        role = node_project_role(cwd, data)
        plans.append(
            CommandPlan(
                args=[manager, "run", script_name],
                cwd=cwd,
                reason=f"Detected nested package.json script: {script_name}.",
                timeout_seconds=request.run_timeout_seconds,
                service_name=role,
                service_role=role,
                expected_url=expected_node_url_for_package(data),
            )
        )
    for cwd in nested_python_project_directories(repository_path):
        plan = python_service_plan_for_directory(request, cwd)
        if plan is not None:
            plans.append(plan)
    return plans


def nested_package_json_files(repository_path: Path) -> list[Path]:
    return [
        path
        for path in nested_files(repository_path, "package.json")
        if path.parent != repository_path
    ]


def nested_files(repository_path: Path, name: str) -> list[Path]:
    return [
        path
        for path in repository_path.rglob(name)
        if path.is_file() and not ignored_nested_path(path.relative_to(repository_path))
    ]


def ignored_nested_path(relative_path: Path) -> bool:
    ignored = {
        ".git",
        ".venv",
        "node_modules",
        "dist",
        "build",
        ".next",
        "coverage",
        "__pycache__",
    }
    return any(part in ignored for part in relative_path.parts)


def package_manager_for_directory(cwd: Path) -> str:
    if (cwd / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (cwd / "yarn.lock").exists():
        return "yarn"
    if (cwd / "bun.lock").exists() or (cwd / "bun.lockb").exists():
        return "bun"
    return "npm"


def read_package_json(package_json_path: Path) -> dict | None:
    try:
        data = json.loads(package_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def node_project_role(cwd: Path, data: dict) -> str:
    name = cwd.name.lower()
    dependencies = package_json_dependencies(data)
    if name in {"api", "server", "backend"} or dependencies & {
        "express",
        "fastify",
        "@nestjs/core",
        "koa",
        "hono",
    }:
        return "backend"
    return "frontend"


def expected_node_url_for_package(data: dict) -> str | None:
    dependencies = package_json_dependencies(data)
    scripts = data.get("scripts", {})
    script_text = " ".join(str(value).lower() for value in scripts.values()) if isinstance(
        scripts,
        dict,
    ) else ""
    if "next" in dependencies or "next " in script_text:
        return "http://localhost:3000"
    if dependencies & {"vite", "react", "vue", "svelte", "@vitejs/plugin-react"}:
        return "http://localhost:5173"
    if dependencies & {"express", "fastify", "@nestjs/core", "koa", "hono"}:
        return "http://localhost:3000"
    return None


def package_json_dependencies(data: dict) -> set[str]:
    dependencies: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        value = data.get(key, {})
        if isinstance(value, dict):
            dependencies.update(str(name) for name in value)
    return dependencies


def nested_python_project_directories(repository_path: Path) -> list[Path]:
    candidates = {
        path.parent
        for name in ("requirements.txt", "pyproject.toml")
        for path in nested_files(repository_path, name)
        if path.parent != repository_path
    }
    return sorted(candidates)


def python_service_plan_for_directory(
    request: SetupWorkflowRequest,
    cwd: Path,
) -> CommandPlan | None:
    if (cwd / "app" / "main.py").exists():
        return CommandPlan(
            args=["python", "-m", "uvicorn", "app.main:app", "--reload"],
            cwd=cwd,
            reason=f"Detected nested FastAPI project: {cwd.name}.",
            timeout_seconds=request.run_timeout_seconds,
            service_name="backend",
            service_role="backend",
            expected_url="http://localhost:8000",
        )
    for entrypoint in ("main.py", "app.py", "server.py"):
        if (cwd / entrypoint).exists():
            return CommandPlan(
                args=["python", entrypoint],
                cwd=cwd,
                reason=f"Detected nested Python entrypoint: {entrypoint}.",
                timeout_seconds=request.run_timeout_seconds,
                service_name="backend",
                service_role="backend",
            )
    return None


def command(
    args: list[str],
    cwd: Path,
    reason: str,
    request: SetupWorkflowRequest,
) -> CommandPlan:
    return CommandPlan(
        args=args,
        cwd=cwd,
        reason=reason,
        timeout_seconds=request.install_timeout_seconds,
    )


def detect_databases(repository_path: Path, project_info: ProjectInfo) -> list[DetectedDatabase]:
    content = _manifest_text(repository_path).lower()
    compose_text = "\n".join(
        (repository_path / path).read_text(encoding="utf-8", errors="ignore")
        for path in project_info.docker.compose_files
        if (repository_path / path).exists()
    ).lower()
    database_markers = {
        "PostgreSQL": ("postgres", "psycopg", "pg", "asyncpg"),
        "MongoDB": ("mongodb", "mongoose", "pymongo"),
        "Redis": ("redis", "ioredis"),
        "MySQL": ("mysql", "pymysql", "mysqlclient"),
        "SQLite": ("sqlite", "better-sqlite3"),
    }
    detected: dict[str, DetectedDatabase] = {}
    for name, markers in database_markers.items():
        source_text = f"{content}\n{compose_text}"
        if any(marker in source_text for marker in markers):
            source = (
                "docker-compose"
                if any(marker in compose_text for marker in markers)
                else "manifest"
            )
            detected[name] = DetectedDatabase(
                name=name,
                source=source,
                requires_service=name != "SQLite",
            )
    return list(detected.values())


def _manifest_text(repository_path: Path) -> str:
    names = (
        "package.json",
        "pyproject.toml",
        "requirements.txt",
        "go.mod",
        "Cargo.toml",
        ".env.example",
    )
    chunks = []
    for name in names:
        path = repository_path / name
        if path.exists():
            chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(chunks)


def _project_has_frontend(project_info: ProjectInfo) -> bool:
    names = {item.name.lower() for item in project_info.frameworks}
    return bool(names & {"next.js", "react", "vue", "angular", "svelte", "sveltekit"})


def _project_has_backend(project_info: ProjectInfo) -> bool:
    names = {item.name.lower() for item in project_info.frameworks}
    return bool(
        names
        & {
            "fastapi",
            "flask",
            "django",
            "express",
            "fastify",
            "nestjs",
            "spring boot",
            "gin",
            "axum",
            "actix web",
        }
    )


def _expected_node_url(project_info: ProjectInfo) -> str | None:
    names = {item.name.lower() for item in project_info.frameworks}
    if "next.js" in names:
        return "http://localhost:3000"
    if "react" in names or "vue" in names or "svelte" in names:
        return "http://localhost:5173"
    return None


def _is_monorepo(repository_path: Path) -> bool:
    workspace_markers = ("pnpm-workspace.yaml", "lerna.json", "nx.json", "turbo.json")
    if any((repository_path / marker).exists() for marker in workspace_markers):
        return True
    package_json_count = sum(
        1 for path in repository_path.glob("*/package.json") if "node_modules" not in path.parts
    )
    pyproject_count = sum(
        1 for path in repository_path.glob("*/pyproject.toml") if ".venv" not in path.parts
    )
    return package_json_count + pyproject_count > 1


def _dedupe_plans(plans: list[CommandPlan]) -> list[CommandPlan]:
    seen: set[tuple[Path, tuple[str, ...]]] = set()
    deduped: list[CommandPlan] = []
    for plan in plans:
        key = (plan.cwd, tuple(plan.args))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(plan)
    return deduped
