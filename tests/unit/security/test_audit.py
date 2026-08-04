from devpilot.security.audit import SecurityAuditEvent, SecurityAuditLogger


def test_default_audit_log_path_is_project_relative(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    logger = SecurityAuditLogger()

    logger.record(
        SecurityAuditEvent(
            tool="shell",
            operation="test",
            status="succeeded",
        )
    )

    assert "DevPilot AI" in str(logger._audit_log_path)
    assert logger._audit_log_path.name == "security-audit.jsonl"
    assert logger._audit_log_path.exists()
