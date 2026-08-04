from argparse import Namespace
from pathlib import Path

from devpilot.cli.main import (
    cmd_chat,
    cmd_run,
    discover_env_requirements,
    main,
    maybe_isolate_postcss_config,
    maybe_prepare_env_files,
    maybe_quarantine_parent_js_config_poison,
    parent_js_config_poison_paths,
)
from devpilot.config.settings import Settings
from devpilot.schemas.repository_intelligence import RepositoryAnswer
from devpilot.schemas.setup_workflow import CommandPlan
from devpilot.services.service_manager import ServiceManager


def test_cli_analyze_prints_detected_project(tmp_path: Path, capsys) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"next":"15.0.0"},"scripts":{"dev":"next dev"}}',
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "page.tsx").write_text("export default function Page(){return null}")

    exit_code = main(["analyze", str(tmp_path)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Repository analysis" in output
    assert "Next.js" in output


def test_cli_version_prints_version(capsys) -> None:
    exit_code = main(["version"])

    assert exit_code == 0
    assert "0.1.6" in capsys.readouterr().out


def test_cli_isolates_vite_tailwind_from_parent_postcss_config(tmp_path: Path) -> None:
    (tmp_path / "postcss.config.js").write_text("", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "package.json").write_text(
        '{"devDependencies":{"vite":"latest","@tailwindcss/vite":"latest"}}',
        encoding="utf-8",
    )

    config_path = maybe_isolate_postcss_config(repo)

    assert config_path == repo / "postcss.config.js"
    assert config_path.read_text(encoding="utf-8") == "export default {};\n"


def test_cli_detects_invalid_parent_js_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("devpilot.cli.main.Path.home", lambda: tmp_path)
    (tmp_path / "package.json").write_text("", encoding="utf-8")
    (tmp_path / "tsconfig.json").write_text("{", encoding="utf-8")
    repo = tmp_path / ".devpilot" / "workspace" / "repo"
    repo.mkdir(parents=True)

    poisons = parent_js_config_poison_paths(repo)

    assert tmp_path / "package.json" in poisons
    assert tmp_path / "tsconfig.json" in poisons


def test_cli_quarantines_invalid_parent_js_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("devpilot.cli.main.Path.home", lambda: tmp_path)
    monkeypatch.setattr("devpilot.cli.main.LocalConfigStore", lambda: type(
        "Store",
        (),
        {"root": tmp_path / ".devpilot"},
    )())
    poisoned = tmp_path / "package.json"
    poisoned.write_text("", encoding="utf-8")
    repo = tmp_path / ".devpilot" / "workspace" / "repo"
    repo.mkdir(parents=True)

    moved = maybe_quarantine_parent_js_config_poison(Namespace(yes=True), repo)

    assert len(moved) == 1
    assert moved[0][0] == poisoned
    assert not poisoned.exists()
    assert moved[0][1].exists()


def test_cli_run_starts_existing_repository_services(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "package.json").write_text(
        '{"scripts":{"dev":"vite"},"dependencies":{"react":"latest","vite":"latest"}}',
        encoding="utf-8",
    )
    launched: list[Path] = []

    def fake_launch(self, plan, *, repository_path):
        launched.append(plan.cwd)
        return type(
            "Service",
            (),
            {
                "role": "frontend",
                "status": "running",
                "health": "healthy",
                "expected_url": "http://localhost:5173",
                "pid": 123,
                "log_path": tmp_path / "service.log",
            },
        )()

    monkeypatch.setattr(ServiceManager, "launch", fake_launch)
    monkeypatch.setattr(ServiceManager, "wait_until_healthy", lambda self, service: service)

    exit_code = cmd_run(
        Namespace(path=str(tmp_path), yes=True),
        Settings(environment="test", database_url="sqlite:///:memory:"),
    )

    assert exit_code == 0
    assert launched == [tmp_path]


def test_cli_chat_prints_answer_without_api_key(tmp_path: Path, monkeypatch, capsys) -> None:
    class FakeRepositoryIntelligenceService:
        async def answer_question(self, question_input):
            return RepositoryAnswer(
                answer="This is a React project.\n\n- Frameworks: React",
                citations=[],
                confidence_score=0.8,
            )

    answers = iter(["what is this repo about and what techstack it used", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(
        "devpilot.cli.main.RepositoryIntelligenceService",
        FakeRepositoryIntelligenceService,
    )

    exit_code = cmd_chat(
        Namespace(path=str(tmp_path)),
        Settings(environment="test", database_url="sqlite:///:memory:", llm_api_key=None),
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "AI provider key is not configured" in output
    assert "This is a React project" in output
    assert "Frameworks: React" in output


def test_cli_prepares_env_files_in_service_directories(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    backend = tmp_path / "backend"
    frontend.mkdir()
    backend.mkdir()
    (frontend / ".env.example").write_text("VITE_API_URL=\n", encoding="utf-8")
    (backend / "settings.py").write_text(
        "import os\n"
        'DATABASE_URL = os.getenv("DATABASE_URL")\n'
        'JWT_SECRET = os.getenv("JWT_SECRET")\n',
        encoding="utf-8",
    )
    service_plans = [
        CommandPlan(
            args=["npm", "run", "dev"],
            cwd=frontend,
            reason="test",
            timeout_seconds=30,
            service_role="frontend",
        ),
        CommandPlan(
            args=["python", "-m", "uvicorn", "app.main:app"],
            cwd=backend,
            reason="test",
            timeout_seconds=30,
            service_role="backend",
        ),
    ]

    written = maybe_prepare_env_files(Namespace(yes=True), tmp_path, service_plans)

    assert frontend / ".env" in written
    assert backend / ".env" in written
    assert "VITE_API_URL=http://localhost:8000" in (frontend / ".env").read_text(
        encoding="utf-8"
    )
    backend_env = (backend / ".env").read_text(encoding="utf-8")
    assert "DATABASE_URL=TODO_SET_LOCAL_URL" in backend_env
    assert "JWT_SECRET=TODO_SET_SECRET" in backend_env


def test_cli_does_not_prepare_env_outside_repository(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"outside-{tmp_path.name}"
    outside.mkdir()
    try:
        (outside / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
        service_plans = [
            CommandPlan(
                args=["npm", "run", "dev"],
                cwd=outside,
                reason="test",
                timeout_seconds=30,
            )
        ]

        requirements = discover_env_requirements(tmp_path, service_plans)

        assert outside not in requirements
    finally:
        (outside / ".env.example").unlink(missing_ok=True)
        outside.rmdir()
