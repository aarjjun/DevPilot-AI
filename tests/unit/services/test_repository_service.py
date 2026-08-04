from sqlalchemy import select

from devpilot.config.settings import Settings
from devpilot.db import Base, models
from devpilot.db.session import create_database_engine, create_session_factory
from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput
from devpilot.services.repository_service import RepositoryService


def test_preferences_round_trip_through_repository_service() -> None:
    settings = Settings(environment="test", database_url="sqlite:///:memory:")
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        service = RepositoryService(session, settings=settings)

        service.set_user_preference(
            user_id="local",
            key="terminal.shell",
            value={"value": "powershell"},
        )
        session.commit()

        assert service.get_user_preference(user_id="local", key="terminal.shell") == {
            "value": "powershell"
        }
    engine.dispose()


def test_debugger_interaction_persists_ai_decision_and_candidate_fix() -> None:
    settings = Settings(environment="test", database_url="sqlite:///:memory:")
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        service = RepositoryService(session, settings=settings)
        service.record_debugger_interaction(
            payload=DebuggerInput(
                error_logs="Module not found: next",
                project_summary="Next.js app with package.json",
                environment_information="node installed, pnpm missing",
            ),
            diagnosis=DebuggerDiagnosis(
                root_cause="Missing dependency install",
                explanation="The logs show Next.js is not available.",
                suggested_fix="Run pnpm install before next dev.",
                confidence_score=0.8,
            ),
        )
        session.commit()

        assert session.scalar(select(models.AIInteraction)).interaction_type == "debugger"
        assert session.scalar(select(models.AIDecision)).decision == "Missing dependency install"
        assert session.scalar(select(models.PreviousFix)).verified is False
    engine.dispose()
