from __future__ import annotations

import builtins
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from devpilot.config.local_config import LocalConfigStore
from devpilot.schemas.setup_workflow import CommandPlan


@dataclass(frozen=True)
class ManagedService:
    name: str
    role: str
    pid: int
    cwd: Path
    command: list[str]
    log_path: Path
    launcher_path: Path
    repository_path: Path
    expected_url: str | None
    port: int | None
    started_at: float
    status: str = "starting"
    health: str = "unknown"

    @property
    def running(self) -> bool:
        return process_is_running(self.pid)


class ServiceManager:
    """Launch, monitor, stop, restart, health-check, and track local services."""

    def __init__(self, store: LocalConfigStore | None = None) -> None:
        self._store = store or LocalConfigStore()
        self._store.ensure()
        self._registry_path = self._store.root / "services.json"
        self._service_log_dir = self._store.logs_path / "services"
        self._launcher_dir = self._store.root / "launchers"
        self._service_log_dir.mkdir(parents=True, exist_ok=True)
        self._launcher_dir.mkdir(parents=True, exist_ok=True)

    def launch(self, plan: CommandPlan, *, repository_path: Path) -> ManagedService:
        name = plan.service_name or plan.service_role or plan.args[0]
        role = plan.service_role or name
        self.stop_conflicting_services(plan=plan, repository_path=repository_path)
        timestamp = int(time.time())
        log_path = self._service_log_dir / f"{name}-{timestamp}.log"
        launcher_path = self._launcher_path(name, timestamp)
        launcher_path.write_text(
            self._launcher_script(plan=plan, log_path=log_path),
            encoding="utf-8",
        )
        pid = self._spawn_terminal(launcher_path, title=f"DevPilot {role}")
        service = ManagedService(
            name=name,
            role=role,
            pid=pid,
            cwd=plan.cwd,
            command=plan.args,
            log_path=log_path,
            launcher_path=launcher_path,
            repository_path=repository_path,
            expected_url=plan.expected_url,
            port=port_from_url(plan.expected_url),
            started_at=time.time(),
            status="starting",
            health="unknown",
        )
        self._upsert(service)
        return service

    def wait_until_healthy(
        self,
        service: ManagedService,
        *,
        timeout_seconds: float = 45,
    ) -> ManagedService:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            if service.running and service.expected_url and url_is_healthy(service.expected_url):
                updated = self._replace_state(service, status="running", health="healthy")
                self._upsert(updated)
                return updated
            diagnosis = diagnose_startup_log(service.log_path)
            if diagnosis:
                updated = self._replace_state(service, status="failed", health="unhealthy")
                self._upsert(updated)
                return updated
            time.sleep(1)
        status = "running" if service.running else "failed"
        health = "unknown" if service.running else "unhealthy"
        updated = self._replace_state(service, status=status, health=health)
        self._upsert(updated)
        return updated

    def list(self, *, repository_path: Path | None = None) -> builtins.list[ManagedService]:
        services = [self._from_dict(item) for item in self._read_registry()]
        if repository_path is not None:
            resolved = repository_path.resolve()
            services = [
                service for service in services if service.repository_path.resolve() == resolved
            ]
        refreshed = [
            service for service in (self._refresh(service) for service in services)
            if service.status != "stopped"
        ]
        self._write_registry([self._to_dict(service) for service in refreshed])
        return refreshed

    def stop_conflicting_services(
        self,
        *,
        plan: CommandPlan,
        repository_path: Path,
    ) -> builtins.list[ManagedService]:
        port = port_from_url(plan.expected_url)
        if port is None:
            return []
        role = plan.service_role or plan.service_name
        resolved_repo = repository_path.resolve()
        conflicts = [
            service
            for service in self.list()
            if service.port == port
            and service.running
            and service.repository_path.resolve() != resolved_repo
            and (role is None or service.role == role or service.name == role)
        ]
        for service in conflicts:
            stop_process(service.pid)
        if conflicts:
            conflict_pids = {service.pid for service in conflicts}
            remaining = [service for service in self.list() if service.pid not in conflict_pids]
            self._write_registry([self._to_dict(item) for item in remaining])
            time.sleep(1)
        return conflicts

    def stop(
        self,
        *,
        role: str | None = None,
        repository_path: Path | None = None,
    ) -> builtins.list[ManagedService]:
        targets = self.list(repository_path=repository_path)
        if role:
            targets = [
                service for service in targets if service.role == role or service.name == role
            ]
        for service in targets:
            stop_process(service.pid)
        remaining = [
            item for item in self.list() if item.pid not in {target.pid for target in targets}
        ]
        self._write_registry([self._to_dict(item) for item in remaining])
        return targets

    def restart(
        self,
        *,
        role: str,
        repository_path: Path | None = None,
    ) -> ManagedService | None:
        targets = self.list(repository_path=repository_path)
        target = next((item for item in targets if item.role == role or item.name == role), None)
        if target is None:
            return None
        self.stop(role=role, repository_path=target.repository_path)
        return self.launch(
            CommandPlan(
                args=target.command,
                cwd=target.cwd,
                reason="Restarting previously managed service.",
                timeout_seconds=30,
                service_name=target.name,
                service_role=target.role,
                expected_url=target.expected_url,
            ),
            repository_path=target.repository_path,
        )

    def latest_log_path(self, role: str | None = None) -> Path | None:
        services = self.list()
        if role:
            services = [
                service for service in services if service.role == role or service.name == role
            ]
        if not services:
            return None
        return max(services, key=lambda service: service.started_at).log_path

    def _launcher_path(self, name: str, timestamp: int) -> Path:
        suffix = ".ps1" if sys.platform == "win32" else ".sh"
        return self._launcher_dir / f"{name}-{timestamp}{suffix}"

    def _launcher_script(
        self,
        *,
        plan: CommandPlan,
        log_path: Path,
    ) -> str:
        if sys.platform == "win32":
            return windows_launcher_script(plan, log_path)
        return posix_launcher_script(plan, log_path)

    def _spawn_terminal(self, launcher_path: Path, *, title: str) -> int:
        if sys.platform == "win32":
            return spawn_windows_terminal(launcher_path, title)
        if sys.platform == "darwin":
            return spawn_macos_terminal(launcher_path)
        return spawn_linux_terminal(launcher_path, title)

    def _upsert(self, service: ManagedService) -> None:
        items = [
            item
            for item in self.list()
            if not (
                item.repository_path.resolve() == service.repository_path.resolve()
                and item.role == service.role
            )
        ]
        items.append(service)
        self._write_registry([self._to_dict(item) for item in items])

    def _refresh(self, service: ManagedService) -> ManagedService:
        if service.status == "failed":
            return service
        status = "running" if service.running else "stopped"
        health = service.health
        if status == "running" and service.expected_url and url_is_healthy(service.expected_url):
            health = "healthy"
        elif status == "stopped":
            health = "unhealthy"
        return self._replace_state(service, status=status, health=health)

    @staticmethod
    def _replace_state(service: ManagedService, *, status: str, health: str) -> ManagedService:
        return ManagedService(
            name=service.name,
            role=service.role,
            pid=service.pid,
            cwd=service.cwd,
            command=service.command,
            log_path=service.log_path,
            launcher_path=service.launcher_path,
            repository_path=service.repository_path,
            expected_url=service.expected_url,
            port=service.port,
            started_at=service.started_at,
            status=status,
            health=health,
        )

    def _read_registry(self) -> builtins.list[dict[str, Any]]:
        if not self._registry_path.exists():
            return []
        data = json.loads(self._registry_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []

    def _write_registry(self, items: builtins.list[dict[str, Any]]) -> None:
        self._registry_path.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _to_dict(service: ManagedService) -> dict[str, Any]:
        return {
            "name": service.name,
            "role": service.role,
            "pid": service.pid,
            "cwd": str(service.cwd),
            "command": service.command,
            "log_path": str(service.log_path),
            "launcher_path": str(service.launcher_path),
            "repository_path": str(service.repository_path),
            "expected_url": service.expected_url,
            "port": service.port,
            "started_at": service.started_at,
            "status": service.status,
            "health": service.health,
        }

    @staticmethod
    def _from_dict(item: dict[str, Any]) -> ManagedService:
        return ManagedService(
            name=str(item["name"]),
            role=str(item["role"]),
            pid=int(item["pid"]),
            cwd=Path(item["cwd"]),
            command=[str(part) for part in item["command"]],
            log_path=Path(item["log_path"]),
            launcher_path=Path(item.get("launcher_path", item["log_path"])),
            repository_path=Path(item["repository_path"]),
            expected_url=item.get("expected_url"),
            port=item.get("port"),
            started_at=float(item["started_at"]),
            status=str(item.get("status", "unknown")),
            health=str(item.get("health", "unknown")),
        )


def windows_launcher_script(
    plan: CommandPlan,
    log_path: Path,
) -> str:
    command = powershell_command(plan.args)
    role = plan.service_role or plan.service_name or plan.args[0]
    display_command = " ".join(plan.args)
    escaped_display_command = escape_powershell_string(display_command)
    escaped_log_path = escape_powershell_string(str(log_path))
    escaped_cwd = escape_powershell_string(str(plan.cwd))
    escaped_role = escape_powershell_string(role)
    return f"""$Host.UI.RawUI.WindowTitle = "DevPilot {escape_powershell_string(role)}"
Set-Location -LiteralPath {powershell_quote(str(plan.cwd))}
$logPath = {powershell_quote(str(log_path))}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $logPath) | Out-Null
$startMessage = "[$(Get-Date -Format o)] DevPilot starting: {escaped_display_command}"
Add-Content -LiteralPath $logPath -Value $startMessage
Write-Host ""
Write-Host "DevPilot service: {escaped_role}" -ForegroundColor Cyan
Write-Host "Working directory: {escaped_cwd}"
Write-Host "Command: {escaped_display_command}"
Write-Host "Logs: {escaped_log_path}"
Write-Host ""
Start-Transcript -Path $logPath -Append | Out-Null
try {{
    {command}
    $exitCode = if ($null -eq $LASTEXITCODE) {{ 0 }} else {{ $LASTEXITCODE }}
}} finally {{
    Stop-Transcript | Out-Null
}}
$exitMessage = "[$(Get-Date -Format o)] DevPilot service exited with code $exitCode"
Add-Content -LiteralPath $logPath -Value $exitMessage
Write-Host ""
Write-Host "DevPilot service exited with code $exitCode." -ForegroundColor Yellow
Write-Host "This window is intentionally kept open so you can inspect the output."
Read-Host "Press Enter to close this service terminal"
"""


def posix_launcher_script(plan: CommandPlan, log_path: Path) -> str:
    command = " ".join(sh_quote(part) for part in plan.args)
    return f"""#!/usr/bin/env sh
cd {sh_quote(str(plan.cwd))} || exit 1
echo "[`date -Iseconds`] DevPilot starting: {command}" | tee -a {sh_quote(str(log_path))}
{command} 2>&1 | tee -a {sh_quote(str(log_path))}
echo "[`date -Iseconds`] DevPilot service exited with code $?" | tee -a {sh_quote(str(log_path))}
printf 'Service exited. Press Enter to close '
read _
"""


def spawn_windows_terminal(launcher_path: Path, title: str) -> int:
    command = [
        "powershell.exe",
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(launcher_path),
    ]
    process = subprocess.Popen(
        command,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    return process.pid


def spawn_macos_terminal(launcher_path: Path) -> int:
    launcher_path.chmod(0o755)
    process = subprocess.Popen(
        ["open", "-a", "Terminal", str(launcher_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return process.pid


def spawn_linux_terminal(launcher_path: Path, title: str) -> int:
    launcher_path.chmod(0o755)
    terminals = [
        ["x-terminal-emulator", "-T", title, "-e", str(launcher_path)],
        ["gnome-terminal", "--title", title, "--", str(launcher_path)],
        ["konsole", "--new-tab", "-p", f"tabtitle={title}", "-e", str(launcher_path)],
        ["xterm", "-T", title, "-e", str(launcher_path)],
    ]
    for command in terminals:
        if shutil.which(command[0]):
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return process.pid
    raise RuntimeError("No supported terminal emulator was found.")


def powershell_command(args: list[str]) -> str:
    if not args:
        return ""
    executable = resolve_command_args(args)[0]
    quoted_args = [powershell_quote(arg) for arg in args[1:]]
    return " ".join(["&", powershell_quote(executable), *quoted_args])


def powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def escape_powershell_string(value: str) -> str:
    return value.replace("`", "``").replace('"', '`"')


def cmd_quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def process_is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return str(pid) in result.stdout
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def resolve_command_args(args: list[str]) -> list[str]:
    if not args:
        return args
    executable = shutil.which(args[0]) or args[0]
    return [executable, *args[1:]]


def stop_process(pid: int) -> None:
    if not process_is_running(pid):
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    os.kill(pid, signal.SIGTERM)


def port_from_url(url: str | None) -> int | None:
    if not url:
        return None
    match = __import__("re").search(r":(?P<port>\d+)(?:/|$)", url)
    return int(match.group("port")) if match else None


def url_is_healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return 200 <= response.status < 500
    except Exception:
        return False


def diagnose_startup_log(log_path: Path) -> str | None:
    if not log_path.exists():
        return None
    text = log_path.read_text(encoding="utf-8", errors="replace").lower()
    markers = (
        "internal server error",
        "failed to load",
        "syntaxerror",
        "missing",
        "eaddrinuse",
        "cannot find module",
        "module not found",
        "traceback",
    )
    return text if any(marker in text for marker in markers) else None


ProcessManager = ServiceManager
ManagedProcess = ManagedService
