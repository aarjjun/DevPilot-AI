def test_security_policy_can_import_before_tools_package() -> None:
    from devpilot.security.policy import LocalSecurityPolicy
    from devpilot.tools.terminal_tool import TerminalTool

    assert LocalSecurityPolicy is not None
    assert TerminalTool is not None
