from argparse import Namespace
from pathlib import Path

from devpilot.cli.main import (
    cmd_run,
    main,
    maybe_isolate_postcss_config,
    maybe_quarantine_parent_js_config_poison,
    parent_js_config_poison_paths,
)
from devpilot.config.settings import Settings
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
    assert "0.1.0" in capsys.readouterr().out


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
