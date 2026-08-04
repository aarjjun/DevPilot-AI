import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SecretFinding:
    """Potential secret discovered before indexing."""

    path: Path
    line_number: int | None
    secret_type: str
    severity: str
    evidence: str


@dataclass(frozen=True)
class SecretScanResult:
    """Repository secret scan output."""

    repository_path: Path
    findings: list[SecretFinding] = field(default_factory=list)

    @property
    def has_findings(self) -> bool:
        return bool(self.findings)


class SecretScanner:
    """Detect obvious local secrets before indexing repository text."""

    SECRET_FILE_NAMES = {".env", ".env.local", ".env.development", ".env.production"}
    IGNORED_DIRS = {".git", "node_modules", "dist", "build", ".next", ".venv", "__pycache__"}
    PATTERNS = [
        ("AWS access key", "critical", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
        ("OpenAI key", "critical", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
        ("Gemini key", "critical", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
        ("JWT secret", "high", re.compile(r"(?i)\bJWT_SECRET\b\s*=\s*['\"]?[^'\"\s]+")),
        (
            "API key",
            "high",
            re.compile(r"(?i)\b(API_KEY|SECRET_KEY|TOKEN)\b\s*=\s*['\"]?[^'\"\s]+"),
        ),
    ]

    def scan_repository(self, repository_path: Path | str) -> SecretScanResult:
        root = Path(repository_path).resolve()
        findings: list[SecretFinding] = []
        for path in sorted(root.rglob("*")):
            if not path.is_file() or self._ignored(path.relative_to(root)):
                continue
            if path.name in self.SECRET_FILE_NAMES:
                findings.append(
                    SecretFinding(
                        path=path.relative_to(root),
                        line_number=None,
                        secret_type="secret file",
                        severity="high",
                        evidence=path.name,
                    )
                )
            findings.extend(self._scan_file(path, root))
        return SecretScanResult(repository_path=root, findings=findings)

    def _scan_file(self, path: Path, root: Path) -> list[SecretFinding]:
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return []

        findings: list[SecretFinding] = []
        for line_number, line in enumerate(content.splitlines(), start=1):
            for secret_type, severity, pattern in self.PATTERNS:
                if pattern.search(line):
                    findings.append(
                        SecretFinding(
                            path=path.relative_to(root),
                            line_number=line_number,
                            secret_type=secret_type,
                            severity=severity,
                            evidence=_redact(line.strip()),
                        )
                    )
        return findings

    @classmethod
    def _ignored(cls, relative_path: Path) -> bool:
        return any(part in cls.IGNORED_DIRS for part in relative_path.parts)


def _redact(value: str) -> str:
    if len(value) <= 12:
        return "***"
    return f"{value[:6]}...{value[-4:]}"
