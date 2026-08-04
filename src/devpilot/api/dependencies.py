from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from devpilot.config.settings import Settings
from devpilot.db.session import session_scope
from devpilot.security.audit import SecurityAuditLogger
from devpilot.security.permissions import ToolPermissionSet
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.services.health_service import HealthService
from devpilot.services.learning_engine import LearningEngine
from devpilot.services.repository_service import RepositoryService


def get_app_settings(request: Request) -> Settings:
    """Return settings attached to the current application instance."""
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_health_service(
    settings: SettingsDep,
) -> HealthService:
    """Provide health checks through FastAPI dependency injection."""
    return HealthService(settings=settings)


def get_db_session(request: Request):
    """Provide a request-scoped database session."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    yield from session_scope(session_factory)


DatabaseSessionDep = Annotated[Session, Depends(get_db_session)]


def get_repository_service(
    settings: SettingsDep,
    session: DatabaseSessionDep,
) -> RepositoryService:
    """Provide the repository-pattern persistence boundary."""
    return RepositoryService(session, settings=settings)


def get_learning_engine(
    session: DatabaseSessionDep,
) -> LearningEngine:
    """Provide the long-term learning memory boundary."""
    return LearningEngine(session)


def get_security_policy(settings: SettingsDep) -> LocalSecurityPolicy:
    """Provide local-first tool execution policy."""
    return LocalSecurityPolicy(
        permissions=ToolPermissionSet(settings.tool_permissions),
        audit_logger=SecurityAuditLogger(settings.security_audit_log_path),
    )
