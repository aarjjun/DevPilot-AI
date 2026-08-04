from pathlib import Path

from devpilot.security.secrets import SecretScanner


def test_secret_scanner_detects_env_files_and_keys(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz\n"
        "GEMINI_API_KEY=AIzaabcdefghijklmnopqrstuvwxyz\n"
        "AWS_ACCESS_KEY_ID=AKIA1234567890ABCDEF\n",
        encoding="utf-8",
    )

    result = SecretScanner().scan_repository(tmp_path)

    assert result.has_findings
    assert {finding.secret_type for finding in result.findings} >= {
        "secret file",
        "OpenAI key",
        "Gemini key",
        "AWS access key",
    }
    assert all("abcdefghijklmnopqrstuvwxyz" not in finding.evidence for finding in result.findings)


def test_secret_scanner_ignores_build_directories(tmp_path: Path) -> None:
    node_modules = tmp_path / "node_modules"
    node_modules.mkdir()
    (node_modules / ".env").write_text("API_KEY=secret", encoding="utf-8")

    result = SecretScanner().scan_repository(tmp_path)

    assert not result.has_findings
