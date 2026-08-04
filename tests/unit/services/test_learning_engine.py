from pathlib import Path

import pytest
from sqlalchemy import select

from devpilot.config.settings import Settings
from devpilot.db import Base, models
from devpilot.db.session import create_database_engine, create_session_factory
from devpilot.schemas.learning import LearningFeedbackRequest
from devpilot.schemas.project_info import CicdInfo, DetectedTechnology, DockerInfo, ProjectInfo
from devpilot.schemas.repository_intelligence import DependencyAnalysis, DependencyItem
from devpilot.services.learning_engine import LearningEngine


def test_learning_engine_stores_repository_analysis_facts(tmp_path: Path) -> None:
    engine, session_factory = make_db()
    repo = make_repo(tmp_path, "source")
    (repo / ".env.example").write_text("DATABASE_URL=\nJWT_SECRET=\n", encoding="utf-8")

    with session_factory() as session:
        learning = LearningEngine(session)
        learning.record_repository_analysis(
            repository_path=repo,
            project_info=project_info(repo),
            dependency_analysis=dependency_analysis(repo),
        )
        session.commit()

        pattern = session.scalar(select(models.LearnedSetupPattern))
        facts = pattern.pattern_metadata["facts"]
        assert pattern.pattern_type == "repository_analysis"
        assert facts["frameworks"] == ["Next.js"]
        assert "fastapi" in facts["dependencies"]
        assert facts["environment_variables"] == ["DATABASE_URL", "JWT_SECRET"]
        assert "node" in facts["required_tools"]
    engine.dispose()


def test_learning_engine_retrieves_similar_previous_knowledge(tmp_path: Path) -> None:
    engine, session_factory = make_db()
    source = make_repo(tmp_path, "source")
    target = make_repo(tmp_path, "target")
    (source / ".env.example").write_text("OPENAI_API_KEY=\n", encoding="utf-8")

    with session_factory() as session:
        learning = LearningEngine(session)
        learning.record_repository_analysis(
            repository_path=source,
            project_info=project_info(source),
            dependency_analysis=dependency_analysis(source),
        )
        session.commit()

        suggestions = learning.suggest_for_project(
            repository_path=target,
            project_info=project_info(target),
            dependency_analysis=dependency_analysis(target),
        )

        assert suggestions
        assert suggestions[0].facts.environment_variables == ["OPENAI_API_KEY"]
        assert suggestions[0].similarity_score > 0.5
    engine.dispose()


def test_learning_feedback_updates_confidence(tmp_path: Path) -> None:
    engine, session_factory = make_db()
    repo = make_repo(tmp_path, "source")

    with session_factory() as session:
        learning = LearningEngine(session)
        pattern = learning.record_repository_analysis(
            repository_path=repo,
            project_info=project_info(repo),
            dependency_analysis=dependency_analysis(repo),
        )
        session.commit()

        approved = learning.record_feedback(
            LearningFeedbackRequest(
                pattern_id=pattern.id,
                repository_path=repo,
                decision="approved",
                note="Worked here.",
            )
        )
        rejected = learning.record_feedback(
            LearningFeedbackRequest(
                pattern_id=pattern.id,
                repository_path=repo,
                decision="rejected",
            )
        )
        session.commit()

        assert approved.confidence_after > approved.confidence_before
        assert rejected.confidence_after < rejected.confidence_before
        assert len(session.scalars(select(models.LearnedSuggestionFeedback)).all()) == 2
    engine.dispose()


def test_learning_feedback_rejects_unknown_pattern() -> None:
    engine, session_factory = make_db()

    with session_factory() as session:
        with pytest.raises(ValueError):
            LearningEngine(session).record_feedback(
                LearningFeedbackRequest(pattern_id="missing", decision="approved")
            )
    engine.dispose()


def make_db():
    settings = Settings(environment="test", database_url="sqlite:///:memory:")
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    return engine, create_session_factory(engine)


def make_repo(tmp_path: Path, name: str) -> Path:
    repo = tmp_path / name
    repo.mkdir()
    (repo / "package.json").write_text(
        '{"dependencies":{"next":"15.0.0"},"scripts":{"dev":"next dev"}}',
        encoding="utf-8",
    )
    return repo


def project_info(root: Path) -> ProjectInfo:
    return ProjectInfo(
        root_path=root,
        languages=[DetectedTechnology(name="TypeScript")],
        frameworks=[DetectedTechnology(name="Next.js")],
        package_managers=[DetectedTechnology(name="npm")],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        build_systems=[DetectedTechnology(name="npm scripts")],
        manifest_files=[Path("package.json")],
    )


def dependency_analysis(root: Path) -> DependencyAnalysis:
    return DependencyAnalysis(
        repository_path=root,
        package_managers=["npm", "pip"],
        dependencies=[
            DependencyItem(
                name="next",
                source_file=Path("package.json"),
                ecosystem="npm",
                version_constraint="15.0.0",
            ),
            DependencyItem(
                name="fastapi",
                source_file=Path("pyproject.toml"),
                ecosystem="python",
                version_constraint=">=0.116.0",
            ),
        ],
        dev_dependencies=[],
        source_files=[Path("package.json")],
    )
