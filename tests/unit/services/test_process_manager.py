from pathlib import Path

from devpilot.config.local_config import LocalConfigStore
from devpilot.schemas.setup_workflow import CommandPlan
from devpilot.services.process_manager import ProcessManager, ServiceManager, resolve_command_args
from devpilot.services.service_manager import spawn_windows_terminal, windows_launcher_script


def test_service_manager_registers_and_filters_services(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ServiceManager, "_spawn_terminal", lambda self, path, title: 12345)
    monkeypatch.setattr("devpilot.services.service_manager.process_is_running", lambda pid: True)
    store = LocalConfigStore(root=tmp_path / ".devpilot")
    manager = ServiceManager(store)
    repository_path = tmp_path / "repo"
    repository_path.mkdir()
    plan = CommandPlan(
        args=["python", "-c", "print('ok')"],
        cwd=repository_path,
        reason="test",
        timeout_seconds=5,
        service_name="backend",
        service_role="backend",
        expected_url="http://localhost:8000",
    )

    process = manager.launch(plan, repository_path=repository_path)
    processes = manager.list(repository_path=repository_path)
    stopped = manager.stop(role="backend", repository_path=repository_path)

    assert processes[0].pid == process.pid
    assert processes[0].expected_url == "http://localhost:8000"
    assert processes[0].port == 8000
    assert processes[0].launcher_path.exists()
    assert stopped[0].role == "backend"


def test_process_manager_aliases_service_manager() -> None:
    assert ProcessManager is ServiceManager


def test_process_manager_resolves_executable_from_path(monkeypatch) -> None:
    monkeypatch.setattr(
        "devpilot.services.service_manager.shutil.which",
        lambda executable: f"C:/tools/{executable}.cmd",
    )

    assert resolve_command_args(["npm", "run", "dev"]) == ["C:/tools/npm.cmd", "run", "dev"]


def test_windows_launcher_keeps_terminal_open(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "devpilot.services.service_manager.resolve_command_args",
        lambda args: ["C:/tools/npm.cmd", *args[1:]],
    )
    plan = CommandPlan(
        args=["npm", "run", "dev"],
        cwd=tmp_path,
        reason="test",
        timeout_seconds=5,
        service_name="frontend",
        service_role="frontend",
        expected_url="http://localhost:5173",
    )

    script = windows_launcher_script(plan, tmp_path / "frontend.log")

    assert "Set-Location -LiteralPath" in script
    assert "& 'C:/tools/npm.cmd' 'run' 'dev'" in script
    assert "Start-Transcript" in script
    assert "Read-Host" in script
    assert "DevPilot service exited with code" in script


def test_windows_launcher_does_not_mount_workspace_to_second_path(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "devpilot.services.service_manager.resolve_command_args",
        lambda args: ["C:/tools/npm.cmd", *args[1:]],
    )
    plan = CommandPlan(
        args=["npm", "run", "dev"],
        cwd=tmp_path,
        reason="test",
        timeout_seconds=5,
        service_name="frontend",
        service_role="frontend",
        expected_url="http://localhost:5173",
    )

    script = windows_launcher_script(plan, tmp_path / "frontend.log")

    assert "subst" not in script
    assert f"Set-Location -LiteralPath '{tmp_path}'" in script


def test_windows_terminal_uses_persistent_powershell_window(
    tmp_path: Path,
    monkeypatch,
) -> None:
    recorded: dict[str, object] = {}

    class FakeProcess:
        pid = 24680

    def fake_popen(command, **kwargs):
        recorded["command"] = command
        recorded["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr("devpilot.services.service_manager.subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        "devpilot.services.service_manager.subprocess.CREATE_NEW_CONSOLE",
        16,
        raising=False,
    )

    pid = spawn_windows_terminal(tmp_path / "frontend.ps1", "DevPilot frontend")

    assert pid == 24680
    assert recorded["command"] == [
        "powershell.exe",
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(tmp_path / "frontend.ps1"),
    ]
    assert recorded["kwargs"]["creationflags"] == 16
    assert "stdin" not in recorded["kwargs"]
    assert "stdout" not in recorded["kwargs"]
    assert "stderr" not in recorded["kwargs"]


def test_stopped_service_is_not_marked_healthy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("devpilot.services.service_manager.process_is_running", lambda pid: False)
    monkeypatch.setattr("devpilot.services.service_manager.url_is_healthy", lambda url: True)
    store = LocalConfigStore(root=tmp_path / ".devpilot")
    manager = ServiceManager(store)
    service = manager._replace_state(
        manager._from_dict(
            {
                "name": "frontend",
                "role": "frontend",
                "pid": 123,
                "cwd": str(tmp_path),
                "command": ["npm", "run", "dev"],
                "log_path": str(tmp_path / "frontend.log"),
                "launcher_path": str(tmp_path / "frontend.ps1"),
                "repository_path": str(tmp_path),
                "expected_url": "http://localhost:5173",
                "port": 5173,
                "started_at": 1.0,
            }
        ),
        status="running",
        health="unknown",
    )

    refreshed = manager._refresh(service)

    assert refreshed.status == "stopped"
    assert refreshed.health == "unhealthy"


def test_service_manager_stops_conflicting_services(tmp_path: Path, monkeypatch) -> None:
    stopped: list[int] = []
    monkeypatch.setattr(ServiceManager, "_spawn_terminal", lambda self, path, title: 222)
    monkeypatch.setattr("devpilot.services.service_manager.process_is_running", lambda pid: True)
    monkeypatch.setattr(
        "devpilot.services.service_manager.stop_process",
        lambda pid: stopped.append(pid),
    )
    store = LocalConfigStore(root=tmp_path / ".devpilot")
    manager = ServiceManager(store)
    first_repo = tmp_path / "first"
    second_repo = tmp_path / "second"
    first_repo.mkdir()
    second_repo.mkdir()
    plan = CommandPlan(
        args=["npm", "run", "dev"],
        cwd=first_repo,
        reason="test",
        timeout_seconds=5,
        service_name="frontend",
        service_role="frontend",
        expected_url="http://localhost:5173",
    )

    first = manager.launch(plan, repository_path=first_repo)
    manager.launch(plan.model_copy(update={"cwd": second_repo}), repository_path=second_repo)

    assert stopped == [first.pid]
