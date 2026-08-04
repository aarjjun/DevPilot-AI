from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from devpilot.config.settings import Settings
from devpilot.db import models
from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_api import SetupRunSummary
from devpilot.schemas.repository_intelligence import RepositoryAnswer, RepositoryIndexResult
from devpilot.schemas.setup_workflow import CapturedLogs, SetupWorkflowRequest, SetupWorkflowResult
from devpilot.services.learning_engine import LearningEngine


class RepositoryService:
    """Repository-pattern boundary for all relational persistence.

    API handlers and agents should use this service instead of importing SQLAlchemy models
    or sessions directly.
    """

    def __init__(self, session: Session, *, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    def record_repository_analysis(
        self,
        *,
        repository_path: Path,
        project_info: ProjectInfo,
        repository_url: str | None = None,
    ) -> None:
        repository = self._get_or_create_repository(repository_url) if repository_url else None
        if repository is not None:
            repository.local_path = str(repository_path)
            repository.repository_metadata = {
                **repository.repository_metadata,
                "latest_project_info": project_info.model_dump(mode="json"),
            }
        self._session.add(
            models.RepositoryAnalysis(
                repository=repository,
                repository_path=str(repository_path),
                project_info=project_info.model_dump(mode="json"),
            )
        )
        self._session.flush()

    def record_setup_result(
        self,
        *,
        run_id: str,
        request: SetupWorkflowRequest,
        result: SetupWorkflowResult,
    ) -> SetupRunSummary:
        repository = self._get_or_create_repository(result.repository_url)
        repository.local_path = (
            str(result.repository_path) if result.repository_path else repository.local_path
        )
        repository.last_commit_sha = result.commit_sha or repository.last_commit_sha

        workflow = models.WorkflowExecution(
            id=run_id,
            repository_id=repository.id,
            workflow_name="repository_setup",
            status=result.status.value,
            request_payload=request.model_dump(mode="json"),
            result_payload=result.model_dump(mode="json"),
            completed_at=datetime.now(UTC),
            error=result.error,
        )
        self._session.add(workflow)

        setup_run = models.SetupRun(
            id=run_id,
            repository=repository,
            workflow_execution=workflow,
            repository_url=result.repository_url,
            branch=request.branch,
            workspace_root=str(request.workspace_root),
            repository_path=str(result.repository_path) if result.repository_path else None,
            commit_sha=result.commit_sha,
            status=result.status.value,
            project_info=_dump_optional(result.project_info),
            environment=_dump_optional(result.environment),
            install_plan=_dump_optional(result.install_plan),
            run_plan=_dump_optional(result.run_plan),
            error=result.error,
        )
        self._session.add(setup_run)
        self._session.flush()

        self._record_clone_event(repository=repository, request=request, result=result)
        self._record_workflow_steps(workflow=workflow, result=result)
        self._record_logs(workflow=workflow, setup_run=setup_run, logs=result.logs)
        self._record_command_history(repository=repository, workflow=workflow, result=result)
        self._record_error_history(
            repository=repository,
            workflow=workflow,
            setup_run=setup_run,
            result=result,
        )
        LearningEngine(self._session).record_setup_result(repository=repository, result=result)
        self._session.flush()
        return SetupRunSummary(run_id=setup_run.id, result=result)

    def list_setup_history(self, *, limit: int = 100) -> list[SetupRunSummary]:
        statement = (
            select(models.SetupRun)
            .options(selectinload(models.SetupRun.workflow_execution))
            .order_by(models.SetupRun.created_at.desc())
            .limit(limit)
        )
        return [self._setup_run_to_summary(run) for run in self._session.scalars(statement)]

    def record_embedding_metadata(
        self,
        *,
        index_result: RepositoryIndexResult,
        embedding_model: str | None = None,
    ) -> None:
        repository = self._find_repository_by_path(index_result.repository_path)
        existing = self._session.scalar(
            select(models.EmbeddingIndex).where(
                models.EmbeddingIndex.collection_name == index_result.collection_name
            )
        )
        if existing is None:
            existing = models.EmbeddingIndex(
                repository=repository,
                repository_path=str(index_result.repository_path),
                collection_name=index_result.collection_name,
                embedding_model=embedding_model or self._settings.gemini_embedding_model,
                parsed_file_count=index_result.parsed_file_count,
                skipped_file_count=index_result.skipped_file_count,
                chunk_count=index_result.chunk_count,
            )
            self._session.add(existing)
        else:
            existing.repository = repository
            existing.repository_path = str(index_result.repository_path)
            existing.embedding_model = embedding_model or self._settings.gemini_embedding_model
            existing.parsed_file_count = index_result.parsed_file_count
            existing.skipped_file_count = index_result.skipped_file_count
            existing.chunk_count = index_result.chunk_count
        self._session.flush()

    def record_repository_answer(
        self,
        *,
        repository_path: Path,
        question: str,
        answer: RepositoryAnswer,
    ) -> None:
        repository = self._find_repository_by_path(repository_path)
        conversation = models.AIConversation(
            repository_id=_optional_id(repository),
            title=question[:512],
            conversation_type="repository_qa",
            summary=answer.answer[:1000],
        )
        self._session.add(conversation)
        self._session.flush()
        self._session.add_all(
            [
                models.AIConversationMessage(
                    conversation=conversation,
                    role="user",
                    content=question,
                ),
                models.AIConversationMessage(
                    conversation=conversation,
                    role="assistant",
                    content=answer.answer,
                    message_metadata={
                        "confidence_score": answer.confidence_score,
                        "citations": [item.model_dump(mode="json") for item in answer.citations],
                    },
                ),
            ]
        )
        self._session.add(
            models.AIInteraction(
                repository_id=_optional_id(repository),
                interaction_type="repository_qa",
                provider="google",
                model=self._settings.gemini_model,
                prompt=question,
                response_payload=answer.model_dump(mode="json"),
                confidence_score=answer.confidence_score,
            )
        )
        self._session.flush()

    def record_debugger_interaction(
        self,
        *,
        payload: DebuggerInput,
        diagnosis: DebuggerDiagnosis,
    ) -> None:
        decision = models.AIDecision(
            decision_type="debugger_root_cause",
            decision=diagnosis.root_cause,
            rationale=diagnosis.explanation,
            confidence_score=diagnosis.confidence_score,
            source_payload=payload.model_dump(mode="json"),
        )
        self._session.add(decision)
        self._session.add(
            models.PreviousFix(
                title=diagnosis.root_cause[:512],
                problem=payload.error_logs,
                solution=diagnosis.suggested_fix,
                verified=False,
                verification_payload={
                    "confidence_score": diagnosis.confidence_score,
                    "explanation": diagnosis.explanation,
                },
            )
        )
        self._session.add(
            models.AIInteraction(
                interaction_type="debugger",
                provider="google",
                model=self._settings.gemini_model,
                prompt=payload.model_dump_json(),
                response_payload=diagnosis.model_dump(mode="json"),
                confidence_score=diagnosis.confidence_score,
            )
        )
        self._session.flush()

    def set_user_preference(self, *, user_id: str, key: str, value: dict) -> None:
        preference = self._session.scalar(
            select(models.UserPreference).where(
                models.UserPreference.user_id == user_id,
                models.UserPreference.key == key,
            )
        )
        if preference is None:
            preference = models.UserPreference(user_id=user_id, key=key, value=value)
            self._session.add(preference)
        else:
            preference.value = value
        self._session.flush()

    def get_user_preference(self, *, user_id: str, key: str) -> dict | None:
        preference = self._session.scalar(
            select(models.UserPreference).where(
                models.UserPreference.user_id == user_id,
                models.UserPreference.key == key,
            )
        )
        return preference.value if preference else None

    def _get_or_create_repository(self, repository_url: str) -> models.Repository:
        normalized_url = _normalize_repository_url(repository_url)
        repository = self._session.scalar(
            select(models.Repository).where(models.Repository.url == normalized_url)
        )
        if repository is not None:
            return repository

        parsed = _parse_repository_url(normalized_url)
        repository = models.Repository(
            url=normalized_url,
            host=parsed["host"],
            owner=parsed["owner"],
            name=parsed["name"],
        )
        self._session.add(repository)
        self._session.flush()
        return repository

    def _find_repository_by_path(self, repository_path: Path) -> models.Repository | None:
        return self._session.scalar(
            select(models.Repository).where(models.Repository.local_path == str(repository_path))
        )

    def _record_clone_event(
        self,
        *,
        repository: models.Repository,
        request: SetupWorkflowRequest,
        result: SetupWorkflowResult,
    ) -> None:
        self._session.add(
            models.RepositoryCloneEvent(
                repository=repository,
                branch=request.branch,
                commit_sha=result.commit_sha,
                destination_path=str(result.repository_path) if result.repository_path else None,
                status=result.status.value,
                completed_at=datetime.now(UTC),
                error=result.error,
            )
        )

    def _record_workflow_steps(
        self,
        *,
        workflow: models.WorkflowExecution,
        result: SetupWorkflowResult,
    ) -> None:
        for index, step in enumerate(result.steps):
            step_payload = step.model_dump(mode="json")
            self._session.add(
                models.WorkflowStepExecution(
                    workflow_execution=workflow,
                    step_order=index,
                    name=step.name.value,
                    status=step.status.value,
                    duration_ms=step.duration_ms,
                    message=step.message,
                    command_payload=step_payload.get("command"),
                    execution_payload=step_payload.get("execution"),
                )
            )
            self._session.add(
                models.AgentExecution(
                    workflow_execution=workflow,
                    agent_name=f"{step.name.value}_agent",
                    status=step.status.value,
                    duration_ms=step.duration_ms,
                    output_payload=step_payload,
                    error=step.message if step.status.value == "failed" else None,
                )
            )

    def _record_logs(
        self,
        *,
        workflow: models.WorkflowExecution,
        setup_run: models.SetupRun,
        logs: CapturedLogs,
    ) -> None:
        entries = [
            ("install_stdout", "stdout", logs.install_stdout),
            ("install_stderr", "stderr", logs.install_stderr),
            ("run_stdout", "stdout", logs.run_stdout),
            ("run_stderr", "stderr", logs.run_stderr),
        ]
        sequence = 0
        for source, stream, content in entries:
            if not content:
                continue
            for line in content.splitlines() or [content]:
                self._session.add(
                    models.LogEntry(
                        workflow_execution=workflow,
                        setup_run=setup_run,
                        source=source,
                        stream=stream,
                        sequence=sequence,
                        content=line,
                    )
                )
                sequence += 1

    def _record_command_history(
        self,
        *,
        repository: models.Repository,
        workflow: models.WorkflowExecution,
        result: SetupWorkflowResult,
    ) -> None:
        for step in result.steps:
            if step.execution is None:
                continue
            execution = step.execution
            executable = execution.args[0] if execution.args else "unknown"
            self._session.add(
                models.CommandHistory(
                    repository_id=repository.id,
                    workflow_execution=workflow,
                    command_type=step.name.value,
                    executable=executable,
                    args=execution.args,
                    cwd=str(execution.cwd),
                    exit_code=execution.exit_code,
                    duration_ms=execution.duration_ms,
                    timed_out=execution.timed_out,
                    succeeded=execution.succeeded,
                    command_metadata={"step": step.model_dump(mode="json")},
                )
            )

    def _record_error_history(
        self,
        *,
        repository: models.Repository,
        workflow: models.WorkflowExecution,
        setup_run: models.SetupRun,
        result: SetupWorkflowResult,
    ) -> None:
        if result.error:
            self._session.add(
                models.ErrorHistory(
                    repository_id=repository.id,
                    workflow_execution=workflow,
                    setup_run_id=setup_run.id,
                    source="setup_workflow",
                    severity="error",
                    message=result.error,
                    error_metadata={"status": result.status.value},
                )
            )
        for step in result.steps:
            if step.status.value != "failed":
                continue
            self._session.add(
                models.ErrorHistory(
                    repository_id=repository.id,
                    workflow_execution=workflow,
                    setup_run_id=setup_run.id,
                    source=step.name.value,
                    severity="error",
                    message=step.message,
                    error_metadata=step.model_dump(mode="json"),
                )
            )

    @staticmethod
    def _setup_run_to_summary(setup_run: models.SetupRun) -> SetupRunSummary:
        payload = setup_run.workflow_execution.result_payload
        return SetupRunSummary(
            run_id=setup_run.id,
            result=SetupWorkflowResult.model_validate(payload),
        )


def _dump_optional(value) -> dict | None:
    return value.model_dump(mode="json") if value is not None else None


def _optional_id(value) -> str | None:
    return value.id if value is not None else None


def _normalize_repository_url(repository_url: str) -> str:
    return repository_url[:-4] if repository_url.endswith(".git") else repository_url


def _parse_repository_url(repository_url: str) -> dict[str, str]:
    parsed = urlparse(repository_url)
    path_parts = [part for part in parsed.path.split("/") if part]
    owner = path_parts[0] if len(path_parts) >= 1 else "unknown"
    name = path_parts[1] if len(path_parts) >= 2 else "unknown"
    return {
        "host": parsed.netloc or "unknown",
        "owner": owner,
        "name": name[:-4] if name.endswith(".git") else name,
    }
