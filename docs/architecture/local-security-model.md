# Local Security Model

DevPilot AI is a local-first desktop application. It does not implement login, registration, JWTs, sessions, or RBAC. Security is focused on controlling local AI execution against the user's machine and workspace.

## Principles

- All cloned repositories live under the configured DevPilot workspace root.
- Each clone receives a dedicated workspace folder, so repeated setup runs do not share a working tree.
- Tools enforce their own permissions before doing work.
- Shell execution uses argument arrays with `shell=False`; shell wrapper commands are classified as dangerous.
- Paths are resolved before use and must remain inside the workspace root.
- Dangerous commands require explicit human approval before execution.
- Repository indexing is blocked when likely secrets are found unless the caller explicitly confirms.
- Every secured tool invocation writes an append-only local audit event.

## Tool Permissions

Configured through `DEVPILOT_TOOL_PERMISSIONS`:

```json
{
  "git": true,
  "docker": true,
  "shell": true,
  "filesystem": true,
  "network": true,
  "environment": true
}
```

Examples:

- Git clone requires `git` and `network`.
- Docker commands require `shell` and `docker`.
- File reads/writes require `filesystem`.
- Environment probes require `environment` and use the secured shell for version checks.

## Command Risk Classes

`Safe`: read-only or low-impact commands such as `python --version`.

`Warning`: commands that may execute repository code or mutate a project workspace, such as package managers, Docker starts, or Git working-tree commands.

`Dangerous`: commands that can destroy data, alter the host machine, or bypass command controls. Examples include:

- `docker system prune`
- `git reset --hard`
- `rm -rf`
- `del`
- `format`
- `shutdown`
- shell wrappers such as `powershell -Command ...`, `cmd /c ...`, `bash -c ...`

Dangerous commands raise `ToolApprovalRequired` unless an approval provider explicitly approves them.

## Secret Scanning Before Indexing

The secret scanner checks for:

- `.env` files
- AWS access keys
- OpenAI keys
- Gemini keys
- JWT secrets
- generic API key, token, and secret assignments

When findings are present, `/api/v1/repositories/index` returns `409 Conflict` unless `allow_secret_indexing` is set to `true`.

## Audit Logs

Tool audit events are written to:

```text
../runtime/logs/security-audit.jsonl
```

Each event includes the tool, operation, status, risk level, workspace root, command or path, timestamp, and metadata. This gives DevPilot durable local observability without multi-user identity features.

## Enforcement Flow

```mermaid
flowchart TD
    A["Tool request"] --> B["Check tool permission"]
    B --> C["Resolve workspace path"]
    C --> D{"Shell command?"}
    D -- "yes" --> E["Classify command risk"]
    E --> F{"Dangerous?"}
    F -- "yes" --> G["Require human approval"]
    F -- "no" --> H["Execute with shell=false"]
    G --> H
    D -- "no" --> I["Run tool operation"]
    H --> J["Write audit event"]
    I --> J
```
