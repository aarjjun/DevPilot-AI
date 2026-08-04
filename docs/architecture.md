# Architecture

DevPilot AI is a CLI-first local developer tool.

```text
devpilot CLI
  -> workflows
  -> agents
  -> tools
  -> operating system
```

Agents coordinate work through tools. Tools never depend on agents. AI is used only for explanations, repository chat, and debugging suggestions.

## Package Layout

- `src/devpilot/cli`: Typer command surface and Rich UI
- `src/devpilot/agents`: deterministic and AI-assisted agents
- `src/devpilot/workflows`: orchestration
- `src/devpilot/tools`: filesystem, Git, terminal, and environment tools
- `src/devpilot/runtime`: runtime service manager boundary
- `src/devpilot/providers`: provider-neutral LLM boundary
- `src/devpilot/services`: persistence, intelligence, vector, and runtime services
- `src/devpilot/config`: settings and local user configuration
- `src/devpilot/storage`: database/session compatibility boundary
- `src/devpilot/prompts`: prompt exports
- `src/devpilot/utils`: shared utilities
