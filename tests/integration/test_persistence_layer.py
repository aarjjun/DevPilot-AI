from pathlib import Path

from sqlalchemy import select

from devpilot.config.settings import Settings
from devpilot.db import Base, models
from devpilot.db.session import create_database_engine, create_session_factory
from devpilot.schemas.project_info import CicdInfo, DetectedTechnology, DockerInfo, ProjectInfo
from devpilot.schemas.setup_workflow import (
    CapturedLogs,
    CommandExecution,
    CommandPlan,
    SetupWorkflowRequest,
    SetupWorkflowResult,
    WorkflowStatus,
    WorkflowStepName,
    WorkflowStepResult,
    WorkflowStepStatus,
)
from devpilot.services.repository_service import RepositoryService


def test_record_setup_result_persists_long_term_memory(tmp_path: Path) -> None:
    settings = Settings(environment="test", database_url="sqlite:///:memory:")
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        service = RepositoryService(session, settings=settings)
        result = setup_result(tmp_path)
        summary = service.record_setup_result(
            run_id="run-1",
            request=SetupWorkflowRequest(
                repository_url="https://github.com/acme/web.git",
                workspace_root=tmp_path,
            ),
            result=result,
        )
        session.commit()

        assert summary.run_id == "run-1"
        assert session.scalar(select(models.Repository).where(models.Repository.name == "web"))
        assert session.scalar(select(models.SetupRun)).status == "succeeded"
        assert session.scalar(select(models.WorkflowExecution)).workflow_name == "repository_setup"
        assert len(session.scalars(select(models.WorkflowStepExecution)).all()) == 2
        assert len(session.scalars(select(models.AgentExecution)).all()) == 2
        assert len(session.scalars(select(models.CommandHistory)).all()) == 1
        assert len(session.scalars(select(models.LogEntry)).all()) == 2
        pattern = session.scalar(select(models.LearnedSetupPattern))
        assert pattern.trigger_fingerprint == "git|next.js|node|pnpm|typescript"
        assert pattern.pattern_metadata["facts"]["startup_commands"] == [
            ["pnpm", "install"],
        ]
    engine.dispose()


def test_record_failed_setup_persists_error_history(tmp_path: Path) -> None:
    settings = Settings(environment="test", database_url="sqlite:///:memory:")
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        service = RepositoryService(session, settings=settings)
        result = setup_result(tmp_path).model_copy(
            update={
                "status": WorkflowStatus.FAILED,
                "error": "Dependency installation failed.",
                "steps": [
                    WorkflowStepResult(
                        name=WorkflowStepName.INSTALL,
                        status=WorkflowStepStatus.FAILED,
                        duration_ms=10,
                        message="install failed",
                    )
                ],
            }
        )
        service.record_setup_result(
            run_id="run-2",
            request=SetupWorkflowRequest(
                repository_url="https://github.com/acme/web.git",
                workspace_root=tmp_path,
            ),
            result=result,
        )
        session.commit()

        errors = session.scalars(select(models.ErrorHistory)).all()
        assert [error.source for error in errors] == ["setup_workflow", "install"]
    engine.dispose()


def setup_result(tmp_path: Path) -> SetupWorkflowResult:
    cwd = tmp_path / "web"
    install_plan = CommandPlan(
        args=["pnpm", "install"],
        cwd=cwd,
        reason="Detected pnpm project.",
        timeout_seconds=600,
    )
    execution = CommandExecution(
        args=["pnpm", "install"],
        cwd=cwd,
        exit_code=0,
        stdout="installed",
        stderr="",
        duration_ms=12,
        timed_out=False,
        succeeded=True,
    )
    return SetupWorkflowResult(
        status=WorkflowStatus.SUCCEEDED,
        repository_url="https://github.com/acme/web.git",
        repository_path=cwd,
        commit_sha="abc123",
        project_info=ProjectInfo(
            root_path=cwd,
            languages=[DetectedTechnology(name="TypeScript")],
            frameworks=[DetectedTechnology(name="Next.js")],
            package_managers=[DetectedTechnology(name="pnpm")],
            docker=DockerInfo(supported=False),
            cicd=CicdInfo(),
            build_systems=[DetectedTechnology(name="npm scripts")],
            manifest_files=[Path("package.json")],
        ),
        install_plan=install_plan,
        logs=CapturedLogs(install_stdout="installed\ncomplete"),
        steps=[
            WorkflowStepResult(
                name=WorkflowStepName.INSTALL,
                status=WorkflowStepStatus.SUCCEEDED,
                duration_ms=12,
                message="Installed dependencies.",
                command=install_plan,
                execution=execution,
            ),
            WorkflowStepResult(
                name=WorkflowStepName.CAPTURE_LOGS,
                status=WorkflowStepStatus.SUCCEEDED,
                duration_ms=1,
                message="Captured logs.",
            ),
        ],
    )
