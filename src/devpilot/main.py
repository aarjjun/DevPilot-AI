from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from devpilot.api.router import api_router
from devpilot.config.settings import Settings, get_settings
from devpilot.db import Base
from devpilot.db.session import create_database_engine, create_session_factory
from devpilot.logging_config import configure_logging
from devpilot.services.setup_run_manager import SetupRunManager
from devpilot.utils.errors import register_exception_handlers
from devpilot.utils.middleware import RequestContextMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    app_settings = settings or get_settings()
    configure_logging(app_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        app.state.db_engine.dispose()

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        debug=app_settings.debug,
        lifespan=lifespan,
        docs_url=f"{app_settings.api_v1_prefix}/docs",
        redoc_url=f"{app_settings.api_v1_prefix}/redoc",
        openapi_url=f"{app_settings.api_v1_prefix}/openapi.json",
    )

    app.state.settings = app_settings
    app.state.db_engine = create_database_engine(app_settings)
    app.state.session_factory = create_session_factory(app.state.db_engine)
    app.state.setup_run_manager = SetupRunManager(
        settings=app_settings,
        session_factory=app.state.session_factory,
    )
    if app_settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(app.state.db_engine)

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin) for origin in app_settings.cors_origins],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=app_settings.api_v1_prefix)

    return app


app = create_app()
