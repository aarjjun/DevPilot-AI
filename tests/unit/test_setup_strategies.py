import json
from pathlib import Path

from devpilot.schemas.project_info import CicdInfo, DetectedTechnology, DockerInfo, ProjectInfo
from devpilot.schemas.setup_workflow import SetupWorkflowRequest
from devpilot.setup_strategies import SetupStrategyEngine


def test_node_strategy_selects_npm_ci_and_dev_script(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"dev": "vite"}, "dependencies": {"vite": "latest"}}),
        encoding="utf-8",
    )
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    project_info = ProjectInfo(
        root_path=tmp_path,
        languages=[DetectedTechnology(name="TypeScript")],
        frameworks=[DetectedTechnology(name="React")],
        package_managers=[DetectedTechnology(name="npm")],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        build_systems=[DetectedTechnology(name="npm scripts")],
        manifest_files=[Path("package.json")],
    )
    request = SetupWorkflowRequest(
        repository_url="https://github.com/acme/web",
        workspace_root=tmp_path,
    )
    engine = SetupStrategyEngine()

    install = engine.install_plan(request, tmp_path, project_info)
    run = engine.run_plan(request, tmp_path, project_info)

    assert install is not None
    assert install.args == ["npm", "ci"]
    assert run is not None
    assert run.args == ["npm", "run", "dev"]
    assert engine.required_executables(tmp_path, project_info) == ["git", "node", "npm"]


def test_python_strategy_selects_requirements_install(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('ok')\n", encoding="utf-8")
    project_info = ProjectInfo(
        root_path=tmp_path,
        languages=[DetectedTechnology(name="Python")],
        frameworks=[],
        package_managers=[DetectedTechnology(name="pip")],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        build_systems=[],
        entrypoint_files=[Path("main.py")],
        manifest_files=[Path("requirements.txt")],
    )
    request = SetupWorkflowRequest(
        repository_url="https://github.com/acme/api",
        workspace_root=tmp_path,
    )
    engine = SetupStrategyEngine()

    install = engine.install_plan(request, tmp_path, project_info)
    run = engine.run_plan(request, tmp_path, project_info)

    assert install is not None
    assert install.args == ["python", "-m", "pip", "install", "-r", "requirements.txt"]
    assert run is not None
    assert run.args == ["python", "main.py"]


def test_execution_plan_detects_frontend_backend_database_and_docker(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"dev": "next dev"},
                "dependencies": {"next": "latest", "react": "latest", "pg": "latest"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  postgres:\n    image: postgres:16\n",
        encoding="utf-8",
    )
    project_info = ProjectInfo(
        root_path=tmp_path,
        languages=[DetectedTechnology(name="TypeScript")],
        frameworks=[DetectedTechnology(name="Next.js"), DetectedTechnology(name="React")],
        package_managers=[DetectedTechnology(name="npm")],
        docker=DockerInfo(
            supported=True,
            compose_files=[Path("docker-compose.yml")],
        ),
        cicd=CicdInfo(),
        build_systems=[DetectedTechnology(name="npm scripts")],
        manifest_files=[Path("package.json"), Path("docker-compose.yml")],
    )
    request = SetupWorkflowRequest(
        repository_url="https://github.com/acme/web",
        workspace_root=tmp_path,
    )

    plan = SetupStrategyEngine().execution_plan(request, tmp_path, project_info)

    assert plan.has_frontend is True
    assert plan.has_backend is False
    assert plan.docker_supported is True
    assert [database.name for database in plan.databases] == ["PostgreSQL"]
    assert [service.service_role for service in plan.service_plans] == ["database", "frontend"]


def test_execution_plan_detects_split_frontend_backend_services(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    backend = tmp_path / "backend"
    frontend.mkdir()
    backend.mkdir()
    (frontend / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"dev": "vite"},
                "dependencies": {"react": "latest", "vite": "latest"},
            }
        ),
        encoding="utf-8",
    )
    (backend / "package.json").write_text(
        json.dumps(
            {
                "scripts": {"dev": "node server.js"},
                "dependencies": {"express": "latest"},
            }
        ),
        encoding="utf-8",
    )
    project_info = ProjectInfo(
        root_path=tmp_path,
        languages=[DetectedTechnology(name="JavaScript")],
        frameworks=[DetectedTechnology(name="React"), DetectedTechnology(name="Express")],
        package_managers=[DetectedTechnology(name="npm")],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        build_systems=[DetectedTechnology(name="npm scripts")],
        manifest_files=[Path("frontend/package.json"), Path("backend/package.json")],
    )
    request = SetupWorkflowRequest(
        repository_url="https://github.com/acme/fullstack",
        workspace_root=tmp_path,
    )

    plan = SetupStrategyEngine().execution_plan(request, tmp_path, project_info)

    services = {(service.service_role, service.cwd.name) for service in plan.service_plans}
    assert ("frontend", "frontend") in services
    assert ("backend", "backend") in services


def test_fastapi_service_plan_uses_repository_app_entrypoint(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    project_info = ProjectInfo(
        root_path=tmp_path,
        languages=[DetectedTechnology(name="Python")],
        frameworks=[DetectedTechnology(name="FastAPI")],
        package_managers=[],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        entrypoint_files=[Path("app/main.py")],
    )
    request = SetupWorkflowRequest(
        repository_url="https://github.com/acme/api",
        workspace_root=tmp_path,
    )

    plan = SetupStrategyEngine().execution_plan(request, tmp_path, project_info)

    assert plan.service_plans[0].args == [
        "python",
        "-m",
        "uvicorn",
        "app.main:app",
        "--reload",
    ]
