from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class CommandRisk(StrEnum):
    """Risk class for local command execution."""

    SAFE = "safe"
    WARNING = "warning"
    DANGEROUS = "dangerous"


@dataclass(frozen=True)
class CommandRiskAssessment:
    """Structured command risk classification."""

    risk: CommandRisk
    reasons: list[str] = field(default_factory=list)
    requires_approval: bool = False


class DangerousCommandClassifier:
    """Deterministically classify shell commands before execution."""

    DANGEROUS_EXECUTABLES = {
        "format",
        "shutdown",
        "reboot",
        "poweroff",
        "diskpart",
    }
    SHELL_EXECUTABLES = {"sh", "bash", "zsh", "cmd", "cmd.exe", "powershell", "pwsh"}
    DELETION_EXECUTABLES = {"rm", "del", "erase", "rmdir", "rd", "remove-item"}
    WARNING_EXECUTABLES = {"docker", "docker-compose", "git", "npm", "pnpm", "yarn", "bun", "pip"}

    def classify(self, args: list[str]) -> CommandRiskAssessment:
        if not args:
            return CommandRiskAssessment(CommandRisk.DANGEROUS, ["Command args are empty."], True)

        executable = Path(args[0]).name.lower().removesuffix(".exe")
        normalized = [arg.lower() for arg in args]
        joined = " ".join(normalized)
        reasons: list[str] = []

        if executable in self.SHELL_EXECUTABLES:
            reasons.append("Arbitrary shell execution is not allowed.")
            return CommandRiskAssessment(CommandRisk.DANGEROUS, reasons, True)

        if executable in self.DANGEROUS_EXECUTABLES:
            reasons.append(f"{executable} can affect the local machine outside the workspace.")

        if executable in self.DELETION_EXECUTABLES:
            reasons.append(
                "Deletion command can remove files recursively or outside the workspace."
            )

        if executable == "git" and "reset" in normalized and "--hard" in normalized:
            reasons.append("git reset --hard discards local changes.")

        if executable in {"docker", "docker-compose"}:
            if "system" in normalized and "prune" in normalized:
                reasons.append("docker system prune deletes Docker cache, images, or containers.")
            elif "down" in normalized and ("--volumes" in normalized or "-v" in normalized):
                reasons.append("docker down with volumes can delete local data.")

        if "rm -rf" in joined or "rm -fr" in joined:
            reasons.append("rm -rf style recursive deletion is destructive.")

        if reasons:
            return CommandRiskAssessment(CommandRisk.DANGEROUS, reasons, True)

        warning_reasons = self._warning_reasons(executable, normalized)
        if warning_reasons:
            return CommandRiskAssessment(CommandRisk.WARNING, warning_reasons, False)

        return CommandRiskAssessment(CommandRisk.SAFE, [], False)

    def _warning_reasons(self, executable: str, normalized: list[str]) -> list[str]:
        reasons: list[str] = []
        if executable in {"docker", "docker-compose"}:
            reasons.append("Docker commands can start containers or access mounted files.")
        if executable == "git" and any(
            item in normalized for item in {"clean", "checkout", "switch"}
        ):
            reasons.append("Git working-tree commands can change local files.")
        if executable in {"npm", "pnpm", "yarn", "bun", "pip"}:
            reasons.append(
                "Package manager commands may execute lifecycle scripts from the repository."
            )
        return reasons
