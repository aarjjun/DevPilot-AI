import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from devpilot.schemas.project_info import (
    CicdInfo,
    DetectedTechnology,
    DetectionSource,
    DockerInfo,
    ProjectInfo,
)
from devpilot.tools.exceptions import ToolExecutionError
from devpilot.tools.file_system_tool import FileSystemTool


class RepositoryAgent:
    """Deterministically analyze repository structure and project metadata."""

    LANGUAGE_EXTENSIONS = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".java": "Java",
        ".go": "Go",
        ".rs": "Rust",
        ".cs": "C#",
        ".php": "PHP",
        ".rb": "Ruby",
        ".kt": "Kotlin",
        ".kts": "Kotlin",
        ".swift": "Swift",
    }
    IGNORED_DIRS = {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "__pycache__",
        "node_modules",
        "dist",
        "build",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
    }
    NODE_FRAMEWORK_DEPENDENCIES = {
        "next": "Next.js",
        "react": "React",
        "vue": "Vue",
        "@angular/core": "Angular",
        "svelte": "Svelte",
        "@sveltejs/kit": "SvelteKit",
        "express": "Express",
        "fastify": "Fastify",
        "@nestjs/core": "NestJS",
    }
    PYTHON_FRAMEWORK_DEPENDENCIES = {
        "fastapi": "FastAPI",
        "django": "Django",
        "flask": "Flask",
        "starlette": "Starlette",
        "litestar": "Litestar",
    }
    RUST_FRAMEWORK_DEPENDENCIES = {
        "axum": "Axum",
        "actix-web": "Actix Web",
        "rocket": "Rocket",
    }
    GO_FRAMEWORK_DEPENDENCIES = {
        "github.com/gin-gonic/gin": "Gin",
        "github.com/labstack/echo": "Echo",
        "github.com/gofiber/fiber": "Fiber",
    }

    def __init__(self, file_system_tool: FileSystemTool | None = None) -> None:
        self._file_system_tool = file_system_tool or FileSystemTool()

    def analyze(self, repository_path: Path | str = ".") -> ProjectInfo:
        """Return deterministic project information for a repository."""
        root_path = self._file_system_tool.resolve_path(repository_path)
        files = self._collect_files(root_path)
        file_by_name = {self._relative(root_path, file).as_posix(): file for file in files}

        package_json = self._read_json_file(file_by_name.get("package.json"))
        pyproject = self._read_text_file(file_by_name.get("pyproject.toml"))
        requirements = self._read_text_file(file_by_name.get("requirements.txt"))
        go_mod = self._read_text_file(file_by_name.get("go.mod"))
        cargo_toml = self._read_text_file(file_by_name.get("Cargo.toml"))
        pom_xml = self._read_text_file(file_by_name.get("pom.xml"))
        gradle_files = [
            file_by_name[name]
            for name in (
                "build.gradle",
                "build.gradle.kts",
                "settings.gradle",
                "settings.gradle.kts",
            )
            if name in file_by_name
        ]

        return ProjectInfo(
            root_path=root_path,
            languages=self._detect_languages(root_path, files),
            frameworks=self._detect_frameworks(
                package_json=package_json,
                pyproject=pyproject,
                requirements=requirements,
                go_mod=go_mod,
                cargo_toml=cargo_toml,
                pom_xml=pom_xml,
                gradle_files=gradle_files,
            ),
            package_managers=self._detect_package_managers(root_path, file_by_name, package_json),
            docker=self._detect_docker(root_path, files),
            cicd=self._detect_cicd(root_path, files),
            build_systems=self._detect_build_systems(
                root_path=root_path,
                file_by_name=file_by_name,
                package_json=package_json,
                pyproject=pyproject,
                pom_xml=pom_xml,
                gradle_files=gradle_files,
            ),
            entrypoint_files=self._detect_entrypoints(root_path, files),
            manifest_files=self._detect_manifest_files(root_path, files),
        )

    def _collect_files(self, root_path: Path) -> list[Path]:
        return [
            path
            for path in root_path.rglob("*")
            if path.is_file() and not self._is_ignored(path.relative_to(root_path))
        ]

    def _detect_languages(self, root_path: Path, files: list[Path]) -> list[DetectedTechnology]:
        counts: Counter[str] = Counter()
        sources: dict[str, list[DetectionSource]] = {}

        for file in files:
            language = self.LANGUAGE_EXTENSIONS.get(file.suffix.lower())
            if language is None:
                continue
            relative = self._relative(root_path, file)
            counts[language] += 1
            sources.setdefault(language, [])
            if len(sources[language]) < 5:
                sources[language].append(
                    DetectionSource(type="file", path=relative, value=file.suffix.lower())
                )

        return [
            DetectedTechnology(name=name, sources=sources[name])
            for name, _ in counts.most_common()
        ]

    def _detect_frameworks(
        self,
        *,
        package_json: tuple[Path, dict[str, Any]] | None,
        pyproject: tuple[Path, str] | None,
        requirements: tuple[Path, str] | None,
        go_mod: tuple[Path, str] | None,
        cargo_toml: tuple[Path, str] | None,
        pom_xml: tuple[Path, str] | None,
        gradle_files: list[Path],
    ) -> list[DetectedTechnology]:
        detected: dict[str, DetectedTechnology] = {}

        if package_json:
            path, data = package_json
            dependencies = self._package_json_dependencies(data)
            for dependency, framework in self.NODE_FRAMEWORK_DEPENDENCIES.items():
                if dependency in dependencies:
                    self._add_detection(
                        detected,
                        framework,
                        DetectionSource(type="dependency", path=Path(path.name), value=dependency),
                        version=dependencies.get(dependency),
                    )

        python_dependency_text = "\n".join(
            content for item in (pyproject, requirements) if item for _, content in [item]
        ).lower()
        for dependency, framework in self.PYTHON_FRAMEWORK_DEPENDENCIES.items():
            dependency_pattern = (
                rf"(^|[^a-z0-9_-]){re.escape(dependency)}([^a-z0-9_-]|$)"
            )
            if re.search(dependency_pattern, python_dependency_text):
                source_path = pyproject[0] if pyproject else requirements[0]  # type: ignore[index]
                self._add_detection(
                    detected,
                    framework,
                    DetectionSource(
                        type="dependency",
                        path=Path(source_path.name),
                        value=dependency,
                    ),
                )

        if go_mod:
            path, content = go_mod
            for dependency, framework in self.GO_FRAMEWORK_DEPENDENCIES.items():
                if dependency in content:
                    self._add_detection(
                        detected,
                        framework,
                        DetectionSource(type="dependency", path=Path(path.name), value=dependency),
                    )

        if cargo_toml:
            path, content = cargo_toml
            for dependency, framework in self.RUST_FRAMEWORK_DEPENDENCIES.items():
                if re.search(rf"(^|\n)\s*{re.escape(dependency)}\s*=", content):
                    self._add_detection(
                        detected,
                        framework,
                        DetectionSource(type="dependency", path=Path(path.name), value=dependency),
                    )

        java_sources: list[tuple[Path, str]] = []
        if pom_xml:
            java_sources.append(pom_xml)
        for gradle_file in gradle_files:
            gradle_content = self._read_text_file(gradle_file)
            if gradle_content:
                java_sources.append(gradle_content)

        spring_boot_source = next(
            (
                path
                for path, content in java_sources
                if "spring-boot" in content.lower()
                or "org.springframework.boot" in content.lower()
            ),
            None,
        )
        if spring_boot_source:
            self._add_detection(
                detected,
                "Spring Boot",
                DetectionSource(
                    type="dependency",
                    path=Path(spring_boot_source.name),
                    value="spring-boot",
                ),
            )

        return list(detected.values())

    def _detect_package_managers(
        self,
        root_path: Path,
        file_by_name: dict[str, Path],
        package_json: tuple[Path, dict[str, Any]] | None,
    ) -> list[DetectedTechnology]:
        detections: list[DetectedTechnology] = []
        lockfile_map = {
            "pnpm-lock.yaml": "pnpm",
            "yarn.lock": "Yarn",
            "package-lock.json": "npm",
            "bun.lockb": "Bun",
            "bun.lock": "Bun",
            "poetry.lock": "Poetry",
            "pdm.lock": "PDM",
            "uv.lock": "uv",
            "Pipfile.lock": "Pipenv",
            "go.sum": "Go modules",
            "Cargo.lock": "Cargo",
        }
        for filename, manager in lockfile_map.items():
            if filename in file_by_name:
                detections.append(
                    DetectedTechnology(
                        name=manager,
                        sources=[
                            DetectionSource(
                                type="file",
                                path=self._relative(root_path, file_by_name[filename]),
                                value=filename,
                            )
                        ],
                    )
                )

        has_package_json = "package.json" in file_by_name

        if package_json:
            path, data = package_json
            package_manager = data.get("packageManager")
            if isinstance(package_manager, str) and package_manager:
                name, _, version = package_manager.partition("@")
                detections.append(
                    DetectedTechnology(
                        name=name,
                        version=version or None,
                        sources=[
                            DetectionSource(
                                type="config",
                                path=self._relative(root_path, path),
                                value="packageManager",
                            )
                        ],
                    )
                )
        if has_package_json and not any(
            detection.name in {"npm", "pnpm", "Yarn", "Bun"} for detection in detections
        ):
            detections.append(
                DetectedTechnology(
                    name="npm",
                    confidence="medium",
                    sources=[
                        DetectionSource(
                            type="file",
                            path=self._relative(root_path, file_by_name["package.json"]),
                            value="package.json",
                        )
                    ],
                )
            )

        if "requirements.txt" in file_by_name and not self._contains_name(detections, "pip"):
            detections.append(
                DetectedTechnology(
                    name="pip",
                    sources=[
                        DetectionSource(
                            type="file",
                            path=self._relative(root_path, file_by_name["requirements.txt"]),
                            value="requirements.txt",
                        )
                    ],
                )
            )
        if "pyproject.toml" in file_by_name and not any(
            self._contains_name(detections, manager)
            for manager in ("uv", "Poetry", "PDM", "pip")
        ):
            detections.append(
                DetectedTechnology(
                    name="pip",
                    confidence="medium",
                    sources=[
                        DetectionSource(
                            type="file",
                            path=self._relative(root_path, file_by_name["pyproject.toml"]),
                            value="pyproject.toml",
                        )
                    ],
                )
            )

        return self._dedupe(detections)

    def _detect_docker(self, root_path: Path, files: list[Path]) -> DockerInfo:
        dockerfiles = [
            self._relative(root_path, file)
            for file in files
            if file.name == "Dockerfile" or file.name.startswith("Dockerfile.")
        ]
        compose_names = {
            "compose.yaml",
            "compose.yml",
            "docker-compose.yaml",
            "docker-compose.yml",
        }
        compose_files = [
            self._relative(root_path, file) for file in files if file.name in compose_names
        ]
        return DockerInfo(
            supported=bool(dockerfiles or compose_files),
            dockerfiles=dockerfiles,
            compose_files=compose_files,
        )

    def _detect_cicd(self, root_path: Path, files: list[Path]) -> CicdInfo:
        providers: dict[str, DetectedTechnology] = {}
        config_files: list[Path] = []

        for file in files:
            relative = self._relative(root_path, file)
            provider = self._ci_provider(relative)
            if provider is None:
                continue
            config_files.append(relative)
            self._add_detection(
                providers,
                provider,
                DetectionSource(type="file", path=relative, value=relative.as_posix()),
            )

        return CicdInfo(providers=list(providers.values()), config_files=config_files)

    def _detect_build_systems(
        self,
        *,
        root_path: Path,
        file_by_name: dict[str, Path],
        package_json: tuple[Path, dict[str, Any]] | None,
        pyproject: tuple[Path, str] | None,
        pom_xml: tuple[Path, str] | None,
        gradle_files: list[Path],
    ) -> list[DetectedTechnology]:
        detections: list[DetectedTechnology] = []

        if package_json:
            path, data = package_json
            scripts = data.get("scripts", {})
            if isinstance(scripts, dict):
                for script_name in ("build", "dev", "start"):
                    if script_name in scripts:
                        detections.append(
                            DetectedTechnology(
                                name="npm scripts",
                                sources=[
                                    DetectionSource(
                                        type="script",
                                        path=self._relative(root_path, path),
                                        value=script_name,
                                    )
                                ],
                            )
                        )
                        break

        config_map = {
            "vite.config.js": "Vite",
            "vite.config.ts": "Vite",
            "webpack.config.js": "Webpack",
            "webpack.config.ts": "Webpack",
            "tsconfig.json": "TypeScript compiler",
            "Makefile": "Make",
            "CMakeLists.txt": "CMake",
            "pyproject.toml": "Python project",
            "setup.py": "setuptools",
            "go.mod": "Go modules",
            "Cargo.toml": "Cargo",
        }
        for filename, build_system in config_map.items():
            if filename in file_by_name:
                detections.append(
                    DetectedTechnology(
                        name=build_system,
                        sources=[
                            DetectionSource(
                                type="file",
                                path=self._relative(root_path, file_by_name[filename]),
                                value=filename,
                            )
                        ],
                    )
                )

        if pyproject and "build-system" in pyproject[1]:
            detections.append(
                DetectedTechnology(
                    name="PEP 517",
                    sources=[
                        DetectionSource(
                            type="config",
                            path=self._relative(root_path, pyproject[0]),
                            value="build-system",
                        )
                    ],
                )
            )
        if pom_xml:
            detections.append(
                DetectedTechnology(
                    name="Maven",
                    sources=[
                        DetectionSource(
                            type="file",
                            path=self._relative(root_path, pom_xml[0]),
                            value="pom.xml",
                        )
                    ],
                )
            )
        for gradle_file in gradle_files:
            detections.append(
                DetectedTechnology(
                    name="Gradle",
                    sources=[
                        DetectionSource(
                            type="file",
                            path=self._relative(root_path, gradle_file),
                            value=gradle_file.name,
                        )
                    ],
                )
            )

        return self._dedupe(detections)

    def _detect_entrypoints(self, root_path: Path, files: list[Path]) -> list[Path]:
        names = {
            "main.py",
            "app.py",
            "server.py",
            "manage.py",
            "index.js",
            "server.js",
            "main.ts",
            "index.ts",
            "main.go",
            "Program.cs",
            "Application.java",
            "main.rs",
        }
        return [self._relative(root_path, file) for file in files if file.name in names]

    def _detect_manifest_files(self, root_path: Path, files: list[Path]) -> list[Path]:
        names = {
            "package.json",
            "pyproject.toml",
            "requirements.txt",
            "go.mod",
            "Cargo.toml",
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "Dockerfile",
            "docker-compose.yml",
            "docker-compose.yaml",
        }
        return [self._relative(root_path, file) for file in files if file.name in names]

    @staticmethod
    def _package_json_dependencies(data: dict[str, Any]) -> dict[str, str]:
        dependencies: dict[str, str] = {}
        for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            value = data.get(key, {})
            if isinstance(value, dict):
                dependencies.update({str(name): str(version) for name, version in value.items()})
        return dependencies

    def _read_json_file(self, path: Path | None) -> tuple[Path, dict[str, Any]] | None:
        if path is None:
            return None
        try:
            content = self._file_system_tool.read_text(path).content
            data = json.loads(content.lstrip("\ufeff"))
        except (OSError, UnicodeDecodeError, ToolExecutionError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        return path, data

    def _read_text_file(self, path: Path | None) -> tuple[Path, str] | None:
        if path is None:
            return None
        try:
            return path, self._file_system_tool.read_text(path).content
        except (OSError, UnicodeDecodeError, ToolExecutionError):
            return None

    @classmethod
    def _is_ignored(cls, relative_path: Path) -> bool:
        return any(part in cls.IGNORED_DIRS for part in relative_path.parts)

    @staticmethod
    def _relative(root_path: Path, path: Path) -> Path:
        return path.relative_to(root_path)

    @staticmethod
    def _add_detection(
        detections: dict[str, DetectedTechnology],
        name: str,
        source: DetectionSource,
        *,
        version: str | None = None,
    ) -> None:
        if name not in detections:
            detections[name] = DetectedTechnology(name=name, version=version, sources=[source])
            return
        detections[name].sources.append(source)

    @staticmethod
    def _contains_name(detections: list[DetectedTechnology], name: str) -> bool:
        return any(detection.name.lower() == name.lower() for detection in detections)

    @staticmethod
    def _dedupe(detections: list[DetectedTechnology]) -> list[DetectedTechnology]:
        by_name: dict[str, DetectedTechnology] = {}
        for detection in detections:
            key = detection.name.lower()
            if key not in by_name:
                by_name[key] = detection
                continue
            by_name[key].sources.extend(detection.sources)
        return list(by_name.values())

    @staticmethod
    def _ci_provider(relative_path: Path) -> str | None:
        path = relative_path.as_posix()
        name = relative_path.name
        if path.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")):
            return "GitHub Actions"
        if name == ".gitlab-ci.yml":
            return "GitLab CI"
        if name == "circle.yml" or path.startswith(".circleci/"):
            return "CircleCI"
        if name == "azure-pipelines.yml":
            return "Azure Pipelines"
        if name == "Jenkinsfile":
            return "Jenkins"
        if name == ".travis.yml":
            return "Travis CI"
        return None
