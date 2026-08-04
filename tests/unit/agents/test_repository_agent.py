import json
from pathlib import Path

from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.tools.file_system_tool import FileSystemTool


def test_repository_agent_detects_nextjs_project(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text(
        "package.json",
        json.dumps(
            {
                "packageManager": "pnpm@9.0.0",
                "scripts": {"dev": "next dev", "build": "next build"},
                "dependencies": {"next": "15.0.0", "react": "19.0.0"},
                "devDependencies": {"typescript": "5.0.0", "vite": "6.0.0"},
            }
        ),
    )
    fs.write_text("pnpm-lock.yaml", "lockfileVersion: '9.0'")
    fs.write_text("tsconfig.json", "{}")
    fs.write_text("Dockerfile", "FROM node:22")
    fs.write_text(".github/workflows/ci.yml", "name: CI")
    fs.write_text("app/page.tsx", "export default function Page() { return null }")

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [language.name for language in project_info.languages] == ["TypeScript"]
    assert {framework.name for framework in project_info.frameworks} >= {"Next.js", "React"}
    assert {manager.name for manager in project_info.package_managers} >= {"pnpm"}
    assert project_info.docker.supported
    assert project_info.docker.dockerfiles == [Path("Dockerfile")]
    assert [provider.name for provider in project_info.cicd.providers] == ["GitHub Actions"]
    assert {build.name for build in project_info.build_systems} >= {
        "npm scripts",
        "TypeScript compiler",
    }


def test_repository_agent_detects_python_fastapi_project(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text(
        "pyproject.toml",
        """
[project]
dependencies = ["fastapi", "uvicorn"]

[build-system]
requires = ["hatchling"]
""".strip(),
    )
    fs.write_text("uv.lock", "")
    fs.write_text("app/main.py", "from fastapi import FastAPI")
    fs.write_text(".gitlab-ci.yml", "stages: [test]")

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [language.name for language in project_info.languages] == ["Python"]
    assert [framework.name for framework in project_info.frameworks] == ["FastAPI"]
    assert [manager.name for manager in project_info.package_managers] == ["uv"]
    assert [provider.name for provider in project_info.cicd.providers] == ["GitLab CI"]
    assert {build.name for build in project_info.build_systems} >= {"Python project", "PEP 517"}


def test_repository_agent_detects_go_and_docker_compose(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text(
        "go.mod",
        """
module example.com/api

require github.com/gin-gonic/gin v1.10.0
""".strip(),
    )
    fs.write_text("go.sum", "")
    fs.write_text("cmd/api/main.go", "package main")
    fs.write_text("docker-compose.yml", "services: {}")
    fs.write_text("Makefile", "test:\n\tgo test ./...")

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [language.name for language in project_info.languages] == ["Go"]
    assert [framework.name for framework in project_info.frameworks] == ["Gin"]
    assert [manager.name for manager in project_info.package_managers] == ["Go modules"]
    assert project_info.docker.compose_files == [Path("docker-compose.yml")]
    assert {build.name for build in project_info.build_systems} >= {"Go modules", "Make"}


def test_repository_agent_defaults_package_json_to_npm(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text("package.json", json.dumps({"scripts": {"build": "vite build"}}))

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [manager.name for manager in project_info.package_managers] == ["npm"]
    assert project_info.package_managers[0].confidence == "medium"


def test_repository_agent_detects_spring_boot_from_gradle(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text(
        "build.gradle",
        """
plugins {
    id 'org.springframework.boot' version '3.5.0'
}
""".strip(),
    )
    fs.write_text("src/main/java/com/example/Application.java", "class Application {}")

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [framework.name for framework in project_info.frameworks] == ["Spring Boot"]
    assert project_info.frameworks[0].sources[0].path == Path("build.gradle")


def test_repository_agent_defaults_pyproject_to_pip(tmp_path: Path) -> None:
    fs = FileSystemTool(workspace_root=tmp_path)
    fs.write_text("pyproject.toml", "[project]\ndependencies = []")
    fs.write_text("app/main.py", "print('ok')")

    project_info = RepositoryAgent(file_system_tool=fs).analyze()

    assert [manager.name for manager in project_info.package_managers] == ["pip"]
    assert project_info.package_managers[0].confidence == "medium"
