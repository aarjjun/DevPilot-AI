# Security Policy

DevPilot AI is a local-first CLI. It does not implement login, sessions, RBAC, or multi-user authentication.

## Supported Security Model

- Workspace isolation for cloned repositories
- Dangerous command classification
- User approval for high-risk commands
- Tool permission controls
- Path traversal protection
- Secret scanning before repository indexing
- Local audit logs for tool and command execution
- Provider credentials stored outside repositories in `~/.devpilot/credentials.enc`

## Reporting a Vulnerability

Please open a private security advisory or contact the maintainer before public disclosure.

Include:

- Affected version
- Reproduction steps
- Impact
- Suggested remediation, if known

## Scope

In scope:

- Command injection
- Path traversal
- Secret exposure
- Unsafe subprocess execution
- Unsafe credential storage

Out of scope:

- Multi-user account security
- Hosted SaaS authentication
- Third-party repository vulnerabilities unrelated to DevPilot
