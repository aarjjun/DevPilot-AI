# CLI-First Architecture

DevPilot AI is a local-first developer setup CLI. The terminal is the primary product surface. The old Next.js dashboard has been removed from the production package.

## Product Boundary

```mermaid
flowchart TD
    CLI["devpilot CLI"] --> Workflow["Workflow Engine"]
    Workflow --> Agents["Deterministic Agents"]
    Agents --> Tools["Tools"]
    Tools --> OS["Local Operating System"]
    CLI --> History["Local History DB"]
    CLI --> Logs["Local Logs"]
    CLI --> Intelligence["Repository Intelligence"]
    API["Optional FastAPI Local API"] --> History
    API --> Logs
    API --> Intelligence
```

Repository setup starts with:

```powershell
devpilot setup https://github.com/org/repository
```

The CLI setup flow is deterministic:

```mermaid
flowchart TD
    Clone["Clone Repository"] --> Analyze["Analyze Repository"]
    Analyze --> Plan["Generate Execution Plan"]
    Plan --> Env["Check Local Environment"]
    Env --> Install["Install Dependencies"]
    Install --> DB["Optionally Start Databases"]
    DB --> Backend["Optionally Start Backend"]
    Backend --> Frontend["Optionally Start Frontend"]
    Frontend --> Guide["Write Developer Guide"]
```

Long-running development servers are started in native terminal windows. The CLI remains usable after startup and never owns the long-running service process.

## Local Configuration

DevPilot stores user-level runtime state in `~/.devpilot`:

- `config.json`: active provider and model
- `credentials.enc`: encrypted local API key
- `history.db`: local SQLite history database
- `logs/`: security audit and execution logs
- `indexes/`: ChromaDB repository indexes
- `services.json`: managed background service registry

On Windows, cloned repositories run from `C:\DevPilot\workspace` to keep project runtime paths isolated from user-home configuration files.

Authentication is managed through:

```powershell
devpilot auth login
devpilot auth status
devpilot auth switch
devpilot auth logout
devpilot auth providers
```

## Service Management

Managed service state is stored in `~/.devpilot/services.json`; service launcher scripts are stored under `~/.devpilot/launchers`; logs are written under `~/.devpilot/logs/services`.

```powershell
devpilot ps
devpilot logs
devpilot logs backend
devpilot logs frontend
devpilot stop
devpilot stop backend
devpilot stop frontend
devpilot restart frontend
```

Setup asks whether to start the application after installation, displays detected services, lets the user choose which services to launch, starts database services before backend services, and starts frontend services last. Each service opens in its own native terminal window. DevPilot records PID, command, working directory, port, start time, status, health, and log path.

## Python Virtual Environments

For Python repositories, DevPilot asks before creating `.venv`. If approved, dependency installation and Python startup commands are rewritten to use the project-local interpreter. The repository records this choice in `.devpilot.json`.

## CLI Presentation

The CLI shell uses Typer for command structure and Rich for terminal rendering. Business logic remains outside the renderer. The presentation layer owns:

- First-run and `devpilot about` splash screens
- Compact branded command headers
- Grouped command help
- Tables for diagnostics, analysis, services, and history
- Panels for success, errors, and summaries
- Rich prompts for approvals and credentials
- Spinners and elapsed timers for long-running installation steps
- Color-coded log rendering

The first-run splash can be disabled with:

```powershell
devpilot config splash off
```

## AI Boundary

AI is not used for deterministic setup decisions. Programmatic logic owns language detection, framework detection, package manager detection, Docker detection, command selection, and environment checks.

AI is reserved for:

- Explaining setup failures
- Producing beginner-friendly setup summaries
- Explaining repository architecture
- Answering repository questions
- Suggesting possible fixes from supplied context

All AI calls go through a provider-neutral `LLMProvider` boundary. Supported providers are Gemini, OpenAI, and OpenRouter. Agents never depend on a concrete provider.

## Reused Components

- Repository analysis remains deterministic through `RepositoryAgent`.
- Setup commands are selected by `SetupStrategyEngine`.
- Shell, filesystem, git, and environment operations remain behind Tools.
- FastAPI remains as an optional local API and history/log access layer.

## Removed Frontend Responsibility

The standalone Next.js dashboard was removed. CLI commands now own setup, runtime management, logs, history, repository chat, and explanations.
