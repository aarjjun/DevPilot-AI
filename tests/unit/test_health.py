from fastapi.testclient import TestClient

from devpilot.config.settings import Settings
from devpilot.main import create_app


def test_default_runtime_paths_are_local_first_when_cwd_changes(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    settings = Settings(environment="test")

    assert settings.runtime_workspace_root.endswith("DevPilot\\workspace")
    assert settings.chroma_path.endswith(".devpilot\\indexes\\chroma")
    assert settings.database_url.replace("\\", "/").endswith(".devpilot/database/history.db")
    assert settings.security_audit_log_path.endswith(".devpilot\\logs\\security-audit.jsonl")


def test_health_endpoint_returns_liveness() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "DevPilot AI"
    assert "x-request-id" in response.headers


def test_readiness_endpoint_returns_checks(tmp_path) -> None:
    app = create_app(
        Settings(
            environment="test",
            database_url="sqlite:///:memory:",
            chroma_path=str(tmp_path / "chroma"),
            gemini_api_key=None,
        )
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/readiness")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    check_names = {check["name"] for check in body["checks"]}
    assert {"api", "llm", "chromadb"} == check_names


def test_logs_websocket_streams_initial_payload(tmp_path) -> None:
    app = create_app(
        Settings(
            environment="test",
            runtime_workspace_root=str(tmp_path),
            database_url="sqlite:///:memory:",
        )
    )
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/logs/ws") as websocket:
            payload = websocket.receive_json()

    assert payload == {"type": "logs", "lines": []}


def test_sqlite_development_database_bootstraps_tables(tmp_path) -> None:
    app = create_app(
        Settings(
            environment="development",
            runtime_workspace_root=str(tmp_path),
            database_url=f"sqlite:///{tmp_path / 'devpilot.db'}",
        )
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/repositories/history")

    assert response.status_code == 200
    assert response.json() == []
