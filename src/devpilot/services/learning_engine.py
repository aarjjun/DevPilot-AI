import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from devpilot.agents.setup_agents import required_executables
from devpilot.db import models
from devpilot.schemas.learning import (
    LearnedStackFacts,
    LearnedSuggestion,
    LearningFeedbackRequest,
    LearningFeedbackResponse,
)
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_intelligence import DependencyAnalysis
from devpilot.schemas.setup_workflow import SetupWorkflowResult


class LearningEngine:
    """Long-term memory for repository setup patterns."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record_repository_analysis(
        self,
        *,
        repository_path: Path,
        project_info: ProjectInfo,
        dependency_analysis: DependencyAnalysis | None = None,
    ) -> models.LearnedSetupPattern:
        facts = self._facts_from_project(
            repository_path=repository_path,
            project_info=project_info,
            dependency_analysis=dependency_analysis,
        )
        return self._upsert_pattern(
            pattern_type="repository_analysis",
            repository=None,
            project_info=project_info,
            facts=facts,
            source_repository_url=None,
            setup_succeeded=None,
            execution_time_ms=None,
        )

    def record_setup_result(
        self,
        *,
        repository: models.Repository,
        result: SetupWorkflowResult,
    ) -> models.LearnedSetupPattern | None:
        if result.project_info is None or result.repository_path is None:
            return None
        facts = self._facts_from_project(
            repository_path=result.repository_path,
            project_info=result.project_info,
        )
        facts.startup_commands = _commands_from_result(result)
        facts.common_failures = _failures_from_result(result)
        facts.execution_time_ms = sum(step.duration_ms for step in result.steps)
        pattern = self._upsert_pattern(
            pattern_type="repository_setup",
            repository=repository,
            project_info=result.project_info,
            facts=facts,
            source_repository_url=result.repository_url,
            setup_succeeded=result.status.value == "succeeded",
            execution_time_ms=facts.execution_time_ms,
        )
        self._merge_successful_fixes(pattern)
        return pattern

    def suggest_for_project(
        self,
        *,
        repository_path: Path,
        project_info: ProjectInfo,
        dependency_analysis: DependencyAnalysis | None = None,
        top_k: int = 3,
    ) -> list[LearnedSuggestion]:
        current_facts = self._facts_from_project(
            repository_path=repository_path,
            project_info=project_info,
            dependency_analysis=dependency_analysis,
        )
        current_tokens = _stack_tokens(current_facts)
        if not current_tokens:
            return []

        patterns = self._session.scalars(
            select(models.LearnedSetupPattern)
            .where(models.LearnedSetupPattern.confidence_score > 0)
            .order_by(models.LearnedSetupPattern.confidence_score.desc())
        ).all()
        suggestions: list[LearnedSuggestion] = []
        current_path = str(repository_path.resolve())
        for pattern in patterns:
            metadata = pattern.pattern_metadata or {}
            source_paths = set(metadata.get("repository_paths", []))
            if not source_paths and metadata.get("repository_path"):
                source_paths.add(str(metadata["repository_path"]))
            if source_paths == {current_path}:
                continue
            facts = LearnedStackFacts.model_validate(metadata.get("facts", {}))
            similarity = _similarity(current_tokens, _stack_tokens(facts))
            if similarity < 0.35:
                continue
            confidence = _bounded((pattern.confidence_score * 0.7) + (similarity * 0.3))
            suggestions.append(
                LearnedSuggestion(
                    pattern_id=pattern.id,
                    source_repository_url=metadata.get("source_repository_url"),
                    stack_summary=_stack_summary(facts),
                    facts=facts,
                    confidence_score=confidence,
                    similarity_score=similarity,
                    rationale=_rationale(current_facts, facts),
                    approved_count=int(metadata.get("approved_count", 0)),
                    rejected_count=int(metadata.get("rejected_count", 0)),
                )
            )

        suggestions.sort(
            key=lambda suggestion: (suggestion.confidence_score, suggestion.similarity_score),
            reverse=True,
        )
        return suggestions[:top_k]

    def record_feedback(self, request: LearningFeedbackRequest) -> LearningFeedbackResponse:
        pattern = self._session.get(models.LearnedSetupPattern, request.pattern_id)
        if pattern is None:
            raise ValueError("Learned suggestion does not exist.")

        metadata = dict(pattern.pattern_metadata or {})
        before = pattern.confidence_score
        if request.decision == "approved":
            metadata["approved_count"] = int(metadata.get("approved_count", 0)) + 1
            after = _bounded(before + 0.08)
        else:
            metadata["rejected_count"] = int(metadata.get("rejected_count", 0)) + 1
            after = _bounded(before - 0.12)
        if request.note:
            metadata.setdefault("feedback_notes", []).append(
                {"decision": request.decision, "note": request.note}
            )
        pattern.confidence_score = after
        pattern.pattern_metadata = metadata

        repository = (
            self._find_repository_by_path(request.repository_path)
            if request.repository_path is not None
            else None
        )
        self._session.add(
            models.LearnedSuggestionFeedback(
                pattern=pattern,
                repository=repository,
                repository_path=str(request.repository_path) if request.repository_path else None,
                decision=request.decision,
                confidence_before=before,
                confidence_after=after,
                feedback_metadata={"note": request.note},
            )
        )
        self._session.flush()
        return LearningFeedbackResponse(
            pattern_id=pattern.id,
            decision=request.decision,
            confidence_before=before,
            confidence_after=after,
        )

    def _upsert_pattern(
        self,
        *,
        pattern_type: str,
        repository: models.Repository | None,
        project_info: ProjectInfo,
        facts: LearnedStackFacts,
        source_repository_url: str | None,
        setup_succeeded: bool | None,
        execution_time_ms: float | None,
    ) -> models.LearnedSetupPattern:
        fingerprint = _fingerprint(facts)
        pattern = self._session.scalar(
            select(models.LearnedSetupPattern).where(
                models.LearnedSetupPattern.pattern_type == pattern_type,
                models.LearnedSetupPattern.trigger_fingerprint == fingerprint,
            )
        )
        language = facts.languages[0] if facts.languages else None
        framework = facts.frameworks[0] if facts.frameworks else None
        package_manager = _package_manager(project_info)
        metadata: dict[str, Any] = {
            "facts": facts.model_dump(mode="json"),
            "repository_path": str(project_info.root_path),
            "repository_paths": [str(project_info.root_path)],
            "source_repository_url": source_repository_url,
            "analyses_count": 1,
            "approved_count": 0,
            "rejected_count": 0,
        }
        if execution_time_ms is not None:
            metadata["last_execution_time_ms"] = execution_time_ms

        if pattern is None:
            pattern = models.LearnedSetupPattern(
                repository=repository,
                pattern_type=pattern_type,
                language=language,
                framework=framework,
                package_manager=package_manager,
                trigger_fingerprint=fingerprint,
                setup_commands=facts.startup_commands,
                run_commands=facts.startup_commands,
                success_count=1 if setup_succeeded else 0,
                failure_count=1 if setup_succeeded is False else 0,
                confidence_score=_initial_confidence(pattern_type, setup_succeeded),
                pattern_metadata=metadata,
            )
            self._session.add(pattern)
            self._session.flush()
            return pattern

        existing_metadata = dict(pattern.pattern_metadata or {})
        existing_facts = LearnedStackFacts.model_validate(existing_metadata.get("facts", {}))
        merged_facts = _merge_facts(existing_facts, facts)
        source_paths = set(existing_metadata.get("repository_paths", []))
        if existing_metadata.get("repository_path"):
            source_paths.add(str(existing_metadata["repository_path"]))
        source_paths.add(str(project_info.root_path))
        preserved_feedback = {
            "approved_count": existing_metadata.get("approved_count", 0),
            "rejected_count": existing_metadata.get("rejected_count", 0),
            "feedback_notes": existing_metadata.get("feedback_notes", []),
        }
        existing_metadata.update(metadata)
        existing_metadata.update(preserved_feedback)
        existing_metadata["repository_paths"] = sorted(source_paths)
        existing_metadata["facts"] = merged_facts.model_dump(mode="json")
        existing_metadata["analyses_count"] = int(existing_metadata.get("analyses_count", 0)) + 1
        existing_metadata.setdefault("approved_count", 0)
        existing_metadata.setdefault("rejected_count", 0)
        pattern.repository = repository or pattern.repository
        pattern.language = language or pattern.language
        pattern.framework = framework or pattern.framework
        pattern.package_manager = package_manager or pattern.package_manager
        pattern.setup_commands = merged_facts.startup_commands or pattern.setup_commands
        pattern.run_commands = merged_facts.startup_commands or pattern.run_commands
        pattern.pattern_metadata = existing_metadata
        if setup_succeeded is True:
            pattern.success_count += 1
        elif setup_succeeded is False:
            pattern.failure_count += 1
        if setup_succeeded is not None:
            total = pattern.success_count + pattern.failure_count
            outcome_confidence = pattern.success_count / total if total else 0.0
            pattern.confidence_score = _bounded(
                max(pattern.confidence_score, 0.45) * 0.5 + outcome_confidence * 0.5
            )
        self._session.flush()
        return pattern

    def _facts_from_project(
        self,
        *,
        repository_path: Path,
        project_info: ProjectInfo,
        dependency_analysis: DependencyAnalysis | None = None,
    ) -> LearnedStackFacts:
        dependencies = []
        if dependency_analysis is not None:
            dependencies = [
                dependency.name
                for dependency in [
                    *dependency_analysis.dependencies,
                    *dependency_analysis.dev_dependencies,
                ]
            ]
        return LearnedStackFacts(
            languages=[technology.name for technology in project_info.languages],
            frameworks=[technology.name for technology in project_info.frameworks],
            dependencies=sorted(set(dependencies)),
            required_tools=required_executables(repository_path, project_info),
            required_versions=_required_versions(project_info),
            environment_variables=_environment_variables(repository_path),
            startup_commands=_startup_commands(repository_path),
        )

    def _merge_successful_fixes(self, pattern: models.LearnedSetupPattern) -> None:
        repository_id = pattern.repository_id
        if repository_id is None:
            return
        fixes = self._session.scalars(
            select(models.PreviousFix).where(
                models.PreviousFix.repository_id == repository_id,
                models.PreviousFix.verified.is_(True),
            )
        ).all()
        if not fixes:
            return
        metadata = dict(pattern.pattern_metadata or {})
        facts = LearnedStackFacts.model_validate(metadata.get("facts", {}))
        facts.successful_fixes = sorted(
            set([*facts.successful_fixes, *(fix.solution for fix in fixes)])
        )
        metadata["facts"] = facts.model_dump(mode="json")
        pattern.pattern_metadata = metadata

    def _find_repository_by_path(self, repository_path: Path | None) -> models.Repository | None:
        if repository_path is None:
            return None
        return self._session.scalar(
            select(models.Repository).where(models.Repository.local_path == str(repository_path))
        )


def _fingerprint(facts: LearnedStackFacts) -> str:
    tokens = sorted(_stack_tokens(facts))
    return "|".join(tokens) or "unknown"


def _stack_tokens(facts: LearnedStackFacts) -> set[str]:
    return {
        item.lower()
        for item in [
            *facts.languages,
            *facts.frameworks,
            *facts.dependencies[:20],
            *facts.required_tools,
        ]
        if item
    }


def _similarity(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _bounded(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 3)


def _initial_confidence(pattern_type: str, setup_succeeded: bool | None) -> float:
    if setup_succeeded is True:
        return 0.68
    if setup_succeeded is False:
        return 0.25
    return 0.35 if pattern_type == "repository_analysis" else 0.2


def _stack_summary(facts: LearnedStackFacts) -> str:
    stack = [*facts.frameworks[:2], *facts.languages[:2]]
    return " + ".join(stack) if stack else "similar repository"


def _rationale(current: LearnedStackFacts, previous: LearnedStackFacts) -> str:
    overlap = sorted(_stack_tokens(current) & _stack_tokens(previous))
    return "Matched previous knowledge on: " + ", ".join(overlap[:8])


def _merge_facts(left: LearnedStackFacts, right: LearnedStackFacts) -> LearnedStackFacts:
    return LearnedStackFacts(
        languages=sorted(set([*left.languages, *right.languages])),
        frameworks=sorted(set([*left.frameworks, *right.frameworks])),
        dependencies=sorted(set([*left.dependencies, *right.dependencies])),
        required_tools=sorted(set([*left.required_tools, *right.required_tools])),
        required_versions={**left.required_versions, **right.required_versions},
        environment_variables=sorted(
            set([*left.environment_variables, *right.environment_variables])
        ),
        startup_commands=_unique_commands([*left.startup_commands, *right.startup_commands]),
        common_failures=sorted(set([*left.common_failures, *right.common_failures])),
        successful_fixes=sorted(set([*left.successful_fixes, *right.successful_fixes])),
        execution_time_ms=right.execution_time_ms or left.execution_time_ms,
    )


def _required_versions(project_info: ProjectInfo) -> dict[str, str]:
    versions: dict[str, str] = {}
    for technology in [
        *project_info.languages,
        *project_info.frameworks,
        *project_info.package_managers,
        *project_info.build_systems,
    ]:
        if technology.version:
            versions[technology.name] = technology.version
    return versions


def _environment_variables(repository_path: Path) -> list[str]:
    names: set[str] = set()
    for path in repository_path.rglob("*"):
        if not path.is_file() or path.name in {".env", ".env.example", ".env.sample"}:
            if path.is_file():
                names.update(_env_names_from_file(path))
            continue
        if path.name.startswith(".env."):
            names.update(_env_names_from_file(path))
    return sorted(names)


def _env_names_from_file(path: Path) -> set[str]:
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return set()
    names = set()
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        names.add(stripped.split("=", 1)[0].strip())
    return names


def _startup_commands(repository_path: Path) -> list[list[str]]:
    package_json = repository_path / "package.json"
    if package_json.exists():
        try:
            import json

            scripts = json.loads(package_json.read_text(encoding="utf-8")).get("scripts", {})
        except Exception:
            scripts = {}
        commands = []
        for script in ("dev", "start", "serve"):
            if script in scripts:
                commands.append(["npm", "run", script])
        if commands:
            return commands
    if (repository_path / "app" / "main.py").exists():
        return [["python", "-m", "uvicorn", "devpilot.main:app"]]
    if (repository_path / "main.py").exists():
        return [["python", "main.py"]]
    return []


def _commands_from_result(result: SetupWorkflowResult) -> list[list[str]]:
    commands = []
    for plan in (result.install_plan, result.run_plan):
        if plan is not None:
            commands.append(plan.args)
    return _unique_commands(commands)


def _failures_from_result(result: SetupWorkflowResult) -> list[str]:
    failures = []
    if result.error:
        failures.append(result.error)
    for step in result.steps:
        if step.status.value == "failed":
            failures.append(step.message)
    logs = [result.logs.install_stderr, result.logs.run_stderr]
    for log in logs:
        if log:
            failures.extend(_interesting_log_lines(log))
    return sorted(set(failures))


def _interesting_log_lines(log: str) -> list[str]:
    patterns = re.compile(r"(error|failed|missing|not found|exception)", re.IGNORECASE)
    return [line.strip() for line in log.splitlines() if patterns.search(line)][:10]


def _unique_commands(commands: list[list[str]]) -> list[list[str]]:
    seen: set[tuple[str, ...]] = set()
    unique = []
    for command in commands:
        key = tuple(command)
        if key in seen:
            continue
        seen.add(key)
        unique.append(command)
    return unique


def _package_manager(project_info: ProjectInfo) -> str | None:
    return project_info.package_managers[0].name if project_info.package_managers else None
