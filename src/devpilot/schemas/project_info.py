from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

DetectionSourceType = Literal["file", "dependency", "script", "config"]


class DetectionSource(BaseModel):
    """Evidence used for a deterministic project detection."""

    type: DetectionSourceType
    path: Path
    value: str


class DetectedTechnology(BaseModel):
    """A detected language, framework, package manager, or build system."""

    name: str
    version: str | None = None
    confidence: Literal["high", "medium", "low"] = "high"
    sources: list[DetectionSource] = Field(default_factory=list)


class DockerInfo(BaseModel):
    """Detected Docker support."""

    supported: bool
    dockerfiles: list[Path] = Field(default_factory=list)
    compose_files: list[Path] = Field(default_factory=list)


class CicdInfo(BaseModel):
    """Detected CI/CD providers and configuration files."""

    providers: list[DetectedTechnology] = Field(default_factory=list)
    config_files: list[Path] = Field(default_factory=list)


class ProjectInfo(BaseModel):
    """Deterministic repository analysis result."""

    root_path: Path
    languages: list[DetectedTechnology] = Field(default_factory=list)
    frameworks: list[DetectedTechnology] = Field(default_factory=list)
    package_managers: list[DetectedTechnology] = Field(default_factory=list)
    docker: DockerInfo
    cicd: CicdInfo
    build_systems: list[DetectedTechnology] = Field(default_factory=list)
    entrypoint_files: list[Path] = Field(default_factory=list)
    manifest_files: list[Path] = Field(default_factory=list)

