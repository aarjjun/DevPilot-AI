from pathlib import Path

from fastapi.testclient import TestClient

from devpilot.config.settings import Settings
from devpilot.main import create_app
from devpilot.schemas.repository_api import SetupRunPhase, SetupRunProgress
from devpilot.schemas.repository_intelligence import (
    DependencyAnalysis,
    RepositoryArchitectureExplanation,
    RepositoryFlowExplanation,
    RepositorySearchResult,
    RetrievedRepositoryContext,
)


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        runtime_workspace_root=str(tmp_path),
        database_url="sqlite:///:memory:",
        gemini_api_key=None,
    )


def test_analyze_repository_endpoint_returns_project_info(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"next":"15.0.0"},"scripts":{"dev":"next dev"}}',
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "page.tsx").write_text("export default function Page() { return null }")
    with TestClient(create_app(make_settings(tmp_path.parent))) as client:
        response = client.post(
            "/api/v1/repositories/analyze",
            json={"repository_path": str(tmp_path)},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["project_info"]["frameworks"][0]["name"] == "Next.js"


def test_analyze_repository_endpoint_validates_missing_path() -> None:
    with TestClient(
        create_app(Settings(environment="test", database_url="sqlite:///:memory:"))
    ) as client:
        response = client.post(
            "/api/v1/repositories/analyze",
            json={"repository_path": "C:/definitely/not/a/repository"},
        )

    assert response.status_code == 404
    assert response.json()["error"] == "http_error"


def test_analyze_repository_endpoint_rejects_paths_outside_workspace(tmp_path: Path) -> None:
    workspace_root = tmp_path / "workspace"
    outside_root = tmp_path / "outside"
    workspace_root.mkdir()
    outside_root.mkdir()
    with TestClient(create_app(make_settings(workspace_root))) as client:
        response = client.post(
            "/api/v1/repositories/analyze",
            json={"repository_path": str(outside_root)},
        )

    assert response.status_code == 403
    assert response.json()["error"] == "http_error"


def test_repository_index_requires_llm_api_key(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        response = client.post(
            "/api/v1/repositories/index",
            json={"repository_path": str(tmp_path)},
        )

    assert response.status_code == 503
    assert response.json()["message"] == "LLM API key is not configured. Run `devpilot auth login`."


def test_code_search_does_not_require_gemini_api_key(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("def health():\n    return 'ok'\n", encoding="utf-8")
    with TestClient(create_app(make_settings(tmp_path.parent))) as client:
        response = client.post(
            "/api/v1/repositories/code-search",
            json={
                "repository_path": str(tmp_path),
                "query": "health",
                "filters": {"language": "python"},
            },
        )

    assert response.status_code == 200
    assert response.json()["result"]["contexts"][0]["path"] == "main.py"


def test_repository_index_warns_before_indexing_secrets(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz", encoding="utf-8")
    with TestClient(
        create_app(
            Settings(
                environment="test",
                runtime_workspace_root=str(tmp_path),
                database_url="sqlite:///:memory:",
                gemini_api_key="test",
            )
        )
    ) as client:
        response = client.post(
            "/api/v1/repositories/index",
            json={"repository_path": str(tmp_path)},
        )

    assert response.status_code == 409
    assert "Secret scan found" in response.json()["message"]


def test_repository_search_endpoint_returns_hybrid_results(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "app.py").write_text("def health():\n    return 'ok'", encoding="utf-8")

    class FakeRepositoryIntelligenceService:
        def hybrid_search(self, request):
            return RepositorySearchResult(
                query=request.query,
                contexts=[
                    RetrievedRepositoryContext(
                        chunk_id="chunk-1",
                        path=Path("app.py"),
                        content="def health():\n    return 'ok'",
                        start_line=1,
                        end_line=2,
                        language="python",
                        score=1,
                    )
                ],
                lexical_matches=1,
                vector_matches=1,
            )

    monkeypatch.setattr(
        "devpilot.api.v1.repositories.RepositoryIntelligenceService",
        FakeRepositoryIntelligenceService,
    )
    settings = Settings(
        environment="test",
        runtime_workspace_root=str(tmp_path.parent),
        database_url="sqlite:///:memory:",
        gemini_api_key="test",
    )
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/repositories/search",
            json={"repository_path": str(tmp_path), "query": "health", "top_k": 5},
        )

    assert response.status_code == 200
    assert response.json()["result"]["contexts"][0]["path"] == "app.py"


def test_repository_architecture_and_flow_endpoints(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "main.py").write_text("def login():\n    return 'token'", encoding="utf-8")
    citation = RetrievedRepositoryContext(
        chunk_id="chunk-auth",
        path=Path("main.py"),
        content="def login():\n    return 'token'",
        start_line=1,
        end_line=2,
    )

    class FakeRepositoryIntelligenceService:
        def explain_architecture(self, repository_path):
            return RepositoryArchitectureExplanation(
                repository_path=repository_path,
                languages=["python"],
                frameworks=["FastAPI"],
                entrypoints=[Path("main.py")],
                major_directories=[],
                explanation="FastAPI app starts in main.py.",
                citations=[citation],
                confidence_score=0.8,
            )

        def explain_authentication_flow(self, repository_path):
            return RepositoryFlowExplanation(
                repository_path=repository_path,
                flow_type="authentication",
                explanation="Authentication is handled in main.py.",
                citations=[citation],
                confidence_score=0.7,
            )

    monkeypatch.setattr(
        "devpilot.api.v1.repositories.RepositoryIntelligenceService",
        FakeRepositoryIntelligenceService,
    )
    settings = Settings(
        environment="test",
        runtime_workspace_root=str(tmp_path.parent),
        database_url="sqlite:///:memory:",
        gemini_api_key="test",
    )
    with TestClient(create_app(settings)) as client:
        architecture = client.post(
            "/api/v1/repositories/architecture",
            json={"repository_path": str(tmp_path)},
        )
        auth_flow = client.post(
            "/api/v1/repositories/flows/authentication",
            json={"repository_path": str(tmp_path)},
        )

    assert architecture.status_code == 200
    assert architecture.json()["architecture"]["languages"] == ["python"]
    assert auth_flow.status_code == 200
    assert auth_flow.json()["flow"]["flow_type"] == "authentication"


def test_repository_dependencies_endpoint_is_deterministic(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies=[]", encoding="utf-8")

    class FakeRepositoryIntelligenceService:
        def analyze_dependencies(self, repository_path):
            return DependencyAnalysis(
                repository_path=repository_path,
                package_managers=["pip"],
                dependencies=[],
                dev_dependencies=[],
                source_files=[Path("pyproject.toml")],
            )

    monkeypatch.setattr(
        "devpilot.api.v1.repositories.RepositoryIntelligenceService",
        FakeRepositoryIntelligenceService,
    )
    with TestClient(create_app(make_settings(tmp_path.parent))) as client:
        response = client.post(
            "/api/v1/repositories/dependencies",
            json={"repository_path": str(tmp_path)},
        )

    assert response.status_code == 200
    assert response.json()["analysis"]["package_managers"] == ["pip"]


def test_learning_suggestions_and_feedback_endpoints(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    source.mkdir()
    target.mkdir()
    for repo in (source, target):
        (repo / "package.json").write_text(
            '{"dependencies":{"next":"15.0.0"},"scripts":{"dev":"next dev"}}',
            encoding="utf-8",
        )

    app = create_app(make_settings(tmp_path))
    with TestClient(app) as client:
        source_analysis = client.post(
            "/api/v1/repositories/analyze",
            json={"repository_path": str(source)},
        )
        target_analysis = client.post(
            "/api/v1/repositories/analyze",
            json={"repository_path": str(target)},
        )
        suggestions = client.post(
            "/api/v1/repositories/learning/suggestions",
            json={"repository_path": str(target), "top_k": 3},
        )

        assert source_analysis.status_code == 200
        assert target_analysis.status_code == 200
        assert suggestions.status_code == 200
        suggestion = suggestions.json()["suggestions"][0]

        feedback = client.post(
            "/api/v1/repositories/learning/feedback",
            json={
                "pattern_id": suggestion["pattern_id"],
                "repository_path": str(target),
                "decision": "approved",
            },
        )

    assert feedback.status_code == 200
    assert feedback.json()["confidence_after"] > feedback.json()["confidence_before"]


def test_start_setup_validates_github_url() -> None:
    with TestClient(
        create_app(Settings(environment="test", database_url="sqlite:///:memory:"))
    ) as client:
        response = client.post(
            "/api/v1/repositories/setup",
            json={"repository_url": "https://example.com/org/repo"},
        )

    assert response.status_code == 422
    assert response.json()["error"] == "validation_error"


def test_start_setup_progress_returns_run_id(tmp_path: Path) -> None:
    class FakeSetupRunManager:
        def start(self, request):
            return "run-123"

    app = create_app(make_settings(tmp_path))
    app.state.setup_run_manager = FakeSetupRunManager()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/repositories/setup/start",
            json={"repository_url": "https://github.com/acme/web"},
        )

    assert response.status_code == 202
    assert response.json()["run_id"] == "run-123"
    assert response.json()["status"] == "running"


def test_get_setup_progress_returns_phase_snapshot(tmp_path: Path) -> None:
    class FakeSetupRunManager:
        def get_progress(self, run_id):
            return SetupRunProgress(
                run_id=run_id,
                status="running",
                repository_url="https://github.com/acme/web",
                current_phase="install",
                percent_complete=62,
                elapsed_seconds=12.5,
                estimated_total_seconds=720,
                phases=[
                    SetupRunPhase(
                        name="install",
                        label="Install",
                        status="running",
                        description="Install dependencies.",
                        estimate="1-10 min",
                    )
                ],
            )

    app = create_app(make_settings(tmp_path))
    app.state.setup_run_manager = FakeSetupRunManager()
    with TestClient(app) as client:
        response = client.get("/api/v1/repositories/setup/run-123")

    assert response.status_code == 200
    assert response.json()["current_phase"] == "install"
    assert response.json()["phases"][0]["status"] == "running"
