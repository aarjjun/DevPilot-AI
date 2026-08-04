import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from devpilot.services.repository_service import RepositoryService

router = APIRouter(prefix="/logs", tags=["logs"])


@router.websocket("/ws")
async def stream_logs(websocket: WebSocket) -> None:
    """Stream persisted setup logs for the local desktop dashboard."""
    await websocket.accept()
    settings = websocket.app.state.settings
    session_factory = websocket.app.state.session_factory
    last_payload: list[str] | None = None
    try:
        while True:
            session = session_factory()
            try:
                history = RepositoryService(session, settings=settings).list_setup_history(limit=1)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
            lines = _log_lines_from_history(history)
            if lines != last_payload:
                await websocket.send_json({"type": "logs", "lines": lines})
                last_payload = lines
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        return


def _log_lines_from_history(history) -> list[str]:
    if not history:
        return []
    logs = history[0].result.logs
    values = [logs.install_stdout, logs.install_stderr, logs.run_stdout, logs.run_stderr]
    return [
        line
        for value in values
        if value
        for line in str(value).splitlines()
    ]
