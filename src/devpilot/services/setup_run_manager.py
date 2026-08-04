from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from uuid import uuid4

from loguru import logger
from sqlalchemy.orm import Session, sessionmaker

from devpilot.config.settings import Settings
from devpilot.schemas.repository_api import SetupRunPhase, SetupRunProgress
from devpilot.schemas.setup_workflow import (
    SetupWorkflowRequest,
    SetupWorkflowResult,
    WorkflowStepResult,
)
from devpilot.security.audit import SecurityAuditLogger
from devpilot.security.permissions import ToolPermissionSet
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.services.repository_service import RepositoryService
from devpilot.workflows.setup_workflow import SetupWorkflow

PHASE_DEFINITIONS = [
    ("clone", "Clone", "Download the repository into an isolated DevPilot workspace.", "5-30 sec"),
    (
        "analyze",
        "Analyze",
        "Detect language, framework, package manager, Docker, CI, and build files.",
        "1-5 sec",
    ),
    (
        "environment_check",
        "Environment",
        "Check local tools such as git, node, npm, python, docker, or go.",
        "1-10 sec",
    ),
    (
        "plan_setup",
        "Plan",
        "Choose deterministic install and run commands from repository files.",
        "<1 sec",
    ),
    (
        "human_approval",
        "Approval",
        "Apply local approval policy before running setup commands.",
        "<1 sec",
    ),
    ("install", "Install", "Install dependencies. This is usually the longest step.", "1-10 min"),
    ("run", "Run", "Start the project and detect whether a dev server becomes ready.", "15-60 sec"),
    ("capture_logs", "Logs", "Capture install and runtime output for diagnosis.", "<1 sec"),
]


@dataclass
class SetupRunRecord:
    run_id: str
    request: SetupWorkflowRequest
    status: str
    started_at: float
    phases: dict[str, SetupRunPhase]
    result: SetupWorkflowResult | None = None
    error: str | None = None


class SetupRunManager:
    """Local in-process setup run tracker for the desktop dashboard."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._lock = threading.Lock()
        self._runs: dict[str, SetupRunRecord] = {}

    def start(self, request: SetupWorkflowRequest) -> str:
        run_id = str(uuid4())
        record = SetupRunRecord(
            run_id=run_id,
            request=request,
            status="running",
            started_at=time.perf_counter(),
            phases=self._initial_phases(),
        )
        with self._lock:
            self._runs[run_id] = record

        thread = threading.Thread(
            target=self._run_workflow,
            args=(run_id, request),
            name=f"setup-run-{run_id}",
            daemon=True,
        )
        thread.start()
        return run_id

    def get_progress(self, run_id: str) -> SetupRunProgress | None:
        with self._lock:
            record = self._runs.get(run_id)
            if record is None:
                return None
            phases = [phase.model_copy() for phase in record.phases.values()]
            status = record.status
            result = record.result
            error = record.error
            started_at = record.started_at

        current = next((phase.name for phase in phases if phase.status == "running"), None)
        completed = sum(1 for phase in phases if phase.status in {"succeeded", "failed", "skipped"})
        percent = round((completed / len(phases)) * 100) if phases else 0
        return SetupRunProgress(
            run_id=run_id,
            status=status,
            repository_url=record.request.repository_url,
            current_phase=current,
            percent_complete=100 if status in {"succeeded", "failed"} else percent,
            elapsed_seconds=round(time.perf_counter() - started_at, 1),
            estimated_total_seconds=720,
            phases=phases,
            result=result,
            error=error,
        )

    def _run_workflow(self, run_id: str, request: SetupWorkflowRequest) -> None:
        try:
            policy = LocalSecurityPolicy(
                permissions=ToolPermissionSet(self._settings.tool_permissions),
                audit_logger=SecurityAuditLogger(self._settings.security_audit_log_path),
            )
            workflow = SetupWorkflow(
                security_policy=policy,
                progress_callback=lambda name, status, step: self._update_phase(
                    run_id,
                    name.value,
                    status,
                    step,
                ),
            )
            result = workflow.run(request)
            session = self._session_factory()
            try:
                RepositoryService(session, settings=self._settings).record_setup_result(
                    run_id=run_id,
                    request=request,
                    result=result,
                )
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            with self._lock:
                record = self._runs[run_id]
                record.result = result
                record.status = result.status.value
                record.error = result.error
        except Exception as exc:
            logger.exception("Setup run failed before completion")
            with self._lock:
                record = self._runs[run_id]
                record.status = "failed"
                record.error = str(exc)

    def _update_phase(
        self,
        run_id: str,
        phase_name: str,
        status: str,
        step: WorkflowStepResult | None,
    ) -> None:
        with self._lock:
            record = self._runs.get(run_id)
            if record is None or phase_name not in record.phases:
                return
            phase = record.phases[phase_name]
            record.phases[phase_name] = phase.model_copy(
                update={
                    "status": status,
                    "message": step.message if step else phase.message,
                    "duration_ms": step.duration_ms if step else phase.duration_ms,
                }
            )

    @staticmethod
    def _initial_phases() -> dict[str, SetupRunPhase]:
        return {
            name: SetupRunPhase(
                name=name,
                label=label,
                status="pending",
                description=description,
                estimate=estimate,
            )
            for name, label, description, estimate in PHASE_DEFINITIONS
        }
