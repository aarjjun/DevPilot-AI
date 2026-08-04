# DevPilot AI Phase 1 Architecture

## Product Intent

DevPilot AI turns a GitHub repository URL into a locally running project with explainable setup steps, deterministic repository analysis, automated environment checks, failure diagnosis, and repository Q&A.

The system must be designed as production software, not a demo. The core architecture separates deterministic tools, AI agents, orchestration workflows, API boundaries, persistence, and UI state so each part can evolve independently.

## Architectural Principles

- Use deterministic inspection before AI reasoning.
- Agents never execute system commands directly.
- Tools expose the only interface to Git, shell, Docker, file system, search, parsing, and environment checks.
- Workflows coordinate agents and tools through explicit state transitions.
- APIs expose stable job-oriented operations to the frontend.
- Long-running setup operations are asynchronous and observable.
- Every step emits structured logs, timing, retries, tool usage, and LLM usage.
- Keep orchestration replaceable so LangGraph can later replace Python workflows without rewriting agents or tools.

## Folder Structure

```text
DevPilot AI/
  backend/
    app/
      agents/
      tools/
      services/
      workflows/
      api/
      models/
      schemas/
      utils/
      config/
    tests/
      unit/
      integration/
      e2e/
  frontend/
    app/
    components/
    lib/
    hooks/
    styles/
    tests/
  infra/
    docker/
    scripts/
  docs/
    architecture/
    api/
    workflows/
    operations/
    roadmap/
  runtime/
    workspaces/
    logs/
    cache/
    indexes/
```

## Folder Responsibilities

### backend/app/agents

Contains AI-facing agent classes. Agents reason, summarize, diagnose, and decide between safe options. They do not call subprocess, Docker, Git, or the file system directly.

### backend/app/tools

Contains deterministic capabilities used by agents and workflows. Tools are thin, typed interfaces over GitPython, terminal execution, Docker, file access, ripgrep, tree-sitter, and machine inspection.

### backend/app/services

Contains domain services that are not agents or tools. Examples include repository analysis, dependency detection, environment variable inference, RAG indexing, job state management, audit logging, and LLM provider access.

### backend/app/workflows

Contains orchestration logic for long-running flows such as onboarding a repository, diagnosing a failed startup, retrying setup, and indexing a repository for Q&A. This should initially be plain Python but designed around explicit workflow state so LangGraph can replace it later.

### backend/app/api

Contains FastAPI routers, dependencies, request handlers, websocket handlers, and streaming endpoints. API code should be thin and delegate to workflows or services.

### backend/app/models

Contains database models for PostgreSQL. These represent persisted entities such as projects, repositories, jobs, workflow steps, tool calls, logs, environment checks, indexed files, and conversations.

### backend/app/schemas

Contains Pydantic request, response, event, and internal DTO schemas. These define the contracts between API, workflow, tools, agents, and frontend.

### backend/app/utils

Contains small reusable helpers with no domain ownership, such as path normalization, URL validation, retry helpers, redaction, version comparison, and time utilities.

### backend/app/config

Contains application settings, environment loading, feature flags, provider configuration, and dependency wiring.

### backend/tests

Contains tests split by blast radius. Unit tests validate deterministic logic and tool interfaces. Integration tests validate Git, Docker, database, ChromaDB, and external provider boundaries. End-to-end tests validate complete onboarding workflows.

### frontend/app

Contains the Next.js app routes and layouts. The first screen should be the usable onboarding interface, not a marketing landing page.

### frontend/components

Contains reusable UI components such as progress timeline, terminal log viewer, repository summary panels, environment checks, diagnosis cards, and Q&A interface.

### frontend/lib

Contains frontend API clients, event stream clients, formatting helpers, type guards, and shared client utilities.

### frontend/hooks

Contains React hooks for workflow status, live logs, repository analysis state, and Q&A interactions.

### frontend/styles

Contains global Tailwind styling and design-system-level styling glue.

### infra/docker

Contains future Docker Compose and service definitions for PostgreSQL, ChromaDB, backend, frontend, and development dependencies.

### infra/scripts

Contains operational scripts for local development, migrations, test setup, and environment checks.

### docs

Contains architecture, API contracts, workflow definitions, operational runbooks, and roadmap documents.

### runtime

Contains local runtime artifacts. This directory is for cloned repositories, captured logs, caches, and local vector indexes during development. Production should move these concerns to managed storage or isolated worker volumes.

## Required APIs

### Project APIs

- `POST /api/projects`
  - Accepts a GitHub repository URL and creates a DevPilot project.
- `GET /api/projects`
  - Lists known projects.
- `GET /api/projects/{project_id}`
  - Returns repository metadata, current status, detected stack, and last run summary.
- `DELETE /api/projects/{project_id}`
  - Removes project metadata and optionally associated runtime artifacts.

### Onboarding Workflow APIs

- `POST /api/projects/{project_id}/onboarding-runs`
  - Starts a full onboarding workflow.
- `GET /api/onboarding-runs/{run_id}`
  - Returns current run status, step states, timing, and final outcome.
- `POST /api/onboarding-runs/{run_id}/cancel`
  - Requests cancellation of a running workflow.
- `POST /api/onboarding-runs/{run_id}/retry`
  - Retries from a failed or selected step.

### Live Event APIs

- `GET /api/onboarding-runs/{run_id}/events`
  - Streams structured workflow events through Server-Sent Events.
- `GET /api/onboarding-runs/{run_id}/logs`
  - Returns captured logs with filtering by step, level, source, and time.
- `GET /api/onboarding-runs/{run_id}/terminal`
  - Streams terminal-style output for UI rendering.

### Repository Analysis APIs

- `GET /api/projects/{project_id}/analysis`
  - Returns deterministic repository analysis.
- `POST /api/projects/{project_id}/analysis/refresh`
  - Re-runs repository analysis.
- `GET /api/projects/{project_id}/files`
  - Returns an indexed file tree with metadata.
- `GET /api/projects/{project_id}/files/content`
  - Returns sanitized file content for supported text files.

### Environment APIs

- `GET /api/environment/checks`
  - Returns host-level tooling availability and versions.
- `GET /api/projects/{project_id}/requirements`
  - Returns required local tools, versions, databases, package managers, and services.
- `POST /api/projects/{project_id}/requirements/check`
  - Compares project requirements against the local environment.

### Setup APIs

- `POST /api/projects/{project_id}/dependencies/install`
  - Starts dependency installation as a managed job.
- `POST /api/projects/{project_id}/config/generate-env-example`
  - Generates or updates a proposed `.env.example`.
- `POST /api/projects/{project_id}/run`
  - Attempts to start the project through the detected run strategy.
- `POST /api/projects/{project_id}/stop`
  - Stops any managed process or compose stack started by DevPilot.

### Diagnosis APIs

- `POST /api/onboarding-runs/{run_id}/diagnoses`
  - Runs failure diagnosis over captured logs, commands, detected stack, and relevant files.
- `GET /api/diagnoses/{diagnosis_id}`
  - Returns diagnosis, likely root causes, confidence, and suggested fixes.
- `POST /api/diagnoses/{diagnosis_id}/apply`
  - Future endpoint for applying safe automated fixes after user approval.

### RAG APIs

- `POST /api/projects/{project_id}/index`
  - Indexes the repository into ChromaDB.
- `GET /api/projects/{project_id}/index/status`
  - Returns indexing status and statistics.
- `POST /api/projects/{project_id}/questions`
  - Answers repository questions using retrieval-augmented generation.
- `GET /api/projects/{project_id}/questions/{question_id}`
  - Returns a stored answer and its cited source files.

### Observability APIs

- `GET /api/onboarding-runs/{run_id}/tool-calls`
  - Returns tool invocation history with timing and outcome.
- `GET /api/onboarding-runs/{run_id}/llm-calls`
  - Returns LLM usage metadata, redacted prompts, token usage, and latency.
- `GET /api/health`
  - Returns application health.
- `GET /api/readiness`
  - Returns dependency readiness for database, vector store, and configured AI provider.

## Agents

### RepositoryAgent

Purpose: Explain and reason about repository structure after deterministic analysis has collected facts.

Inputs:
- File tree summaries
- Detected languages, frameworks, package managers, build tools, CI/CD, Docker files
- Key configuration files

Outputs:
- Human-readable architecture summary
- Important entrypoints
- Service boundaries
- Risk areas
- Suggested reading path

Allowed tools:
- FileSystemTool
- SearchTool
- ParserTool

### SetupAgent

Purpose: Decide setup strategy from deterministic requirements and explain installation or startup decisions.

Inputs:
- Package manager detection
- Lockfiles
- Scripts
- Docker support
- Environment check results
- Prior step outcomes

Outputs:
- Install plan
- Run plan
- Ordered setup steps
- Retry recommendations

Allowed tools:
- TerminalTool
- DockerTool
- FileSystemTool

### EnvironmentAgent

Purpose: Reason about local machine compatibility after deterministic version and binary checks.

Inputs:
- Required tool versions
- Installed tool versions
- OS information
- Shell availability
- Docker status

Outputs:
- Compatibility report
- Missing tools
- Version mismatches
- Installation guidance

Allowed tools:
- EnvironmentTool
- TerminalTool

### DebuggerAgent

Purpose: Diagnose failed installs, failed builds, failed starts, and service crashes using logs plus relevant repository context.

Inputs:
- Failed command
- Exit code
- stdout and stderr
- Runtime logs
- Detected stack
- Relevant files retrieved through search or RAG

Outputs:
- Likely root cause
- Confidence level
- Plain-English explanation
- Suggested fixes
- Retry strategy

Allowed tools:
- SearchTool
- FileSystemTool
- ParserTool

### MentorAgent

Purpose: Help developers understand unfamiliar repositories through guided explanations and RAG-backed Q&A.

Inputs:
- User question
- Retrieved chunks
- Repository analysis
- File citations

Outputs:
- Grounded answer
- Source references
- Follow-up learning path

Allowed tools:
- SearchTool
- FileSystemTool
- ParserTool

## Tools

### GitTool

Responsibilities:
- Validate GitHub URLs
- Clone repositories
- Read remotes
- Get current branch and commit
- Inspect tracked files
- Support shallow clone options

Primary implementation:
- GitPython

### TerminalTool

Responsibilities:
- Run allowlisted commands
- Capture stdout, stderr, exit code, duration, and working directory
- Stream process output
- Enforce timeouts
- Redact secrets
- Prevent unsafe command execution

Primary implementation:
- Python subprocess or asyncio subprocess behind a typed interface

### DockerTool

Responsibilities:
- Detect Docker availability
- Inspect Docker Compose files
- Start and stop compose stacks
- Capture container logs
- Check container health

Primary implementation:
- Docker CLI through TerminalTool initially
- Docker SDK can be added later if needed

### FileSystemTool

Responsibilities:
- Read safe text files
- Write generated files only after policy checks
- List directories
- Detect config files
- Normalize paths
- Enforce workspace boundaries

Primary implementation:
- pathlib and typed file policies

### EnvironmentTool

Responsibilities:
- Detect installed local tools
- Parse tool versions
- Compare semantic versions
- Detect OS and shell capabilities
- Check required ports

Primary implementation:
- Platform APIs plus TerminalTool for version commands

### SearchTool

Responsibilities:
- Search repository text
- Find definitions, config keys, scripts, and environment variable usage
- Provide ranked file snippets

Primary implementation:
- ripgrep

### ParserTool

Responsibilities:
- Parse supported source files structurally
- Extract imports, exports, symbols, routes, entrypoints, and dependency edges
- Support future code map generation

Primary implementation:
- tree-sitter

## Services

### RepositoryAnalysisService

Builds deterministic facts from repository contents: language, framework, package manager, scripts, Docker support, databases, CI/CD, build tools, and entrypoints.

### RequirementDetectionService

Converts repository facts into required local capabilities, including runtime versions, package managers, database services, Docker needs, and ports.

### EnvironmentCheckService

Compares requirements against the host environment using EnvironmentTool and version policies.

### DependencyInstallService

Selects and executes dependency installation commands through SetupAgent-approved plans and TerminalTool.

### RuntimeService

Starts, monitors, and stops applications or Docker Compose stacks. Captures logs and process metadata.

### EnvExampleService

Detects environment variable references, existing examples, documentation hints, and generates a proposed `.env.example`.

### RagIndexService

Chunks repository content, creates embeddings, stores vectors in ChromaDB, and maintains source citations.

### QuestionAnsweringService

Retrieves relevant chunks and delegates grounded answers to MentorAgent.

### ObservabilityService

Records workflow events, tool calls, timings, errors, retries, and LLM usage.

## Workflows

### Repository Onboarding Workflow

```text
GitHub URL
  -> validate URL
  -> create project
  -> clone repository
  -> analyze repository
  -> detect requirements
  -> check local environment
  -> create setup plan
  -> install dependencies
  -> generate missing config proposal
  -> run project
  -> evaluate startup health
  -> index repository
  -> produce final summary
```

Failure path:

```text
step failure
  -> capture logs and command context
  -> retrieve relevant repository files
  -> DebuggerAgent diagnosis
  -> suggest fix
  -> retry safe step when allowed
  -> mark workflow failed if retries exhausted
```

### Repository Analysis Workflow

```text
repository path
  -> read file tree
  -> inspect package manifests
  -> inspect lockfiles
  -> inspect Docker files
  -> inspect CI/CD files
  -> inspect framework config
  -> inspect database hints
  -> parse code entrypoints
  -> persist analysis
  -> RepositoryAgent explanation
```

### Environment Check Workflow

```text
project requirements
  -> check installed binaries
  -> read installed versions
  -> compare version constraints
  -> check Docker daemon if needed
  -> check port availability
  -> persist compatibility report
  -> EnvironmentAgent explanation
```

### Setup Workflow

```text
analysis + requirements + environment report
  -> choose package manager
  -> choose install command
  -> install dependencies
  -> detect env requirements
  -> generate .env.example proposal when missing
  -> choose run command or compose strategy
  -> start project
  -> stream logs
```

### Debugging Workflow

```text
failed step context
  -> normalize logs
  -> classify failure type
  -> retrieve related files
  -> identify likely root causes
  -> generate plain-English diagnosis
  -> recommend next action
  -> optionally retry allowed command
```

### RAG Workflow

```text
repository path
  -> filter unsupported files
  -> chunk code and docs
  -> attach metadata
  -> embed chunks
  -> store in ChromaDB
  -> retrieve by question
  -> answer with citations
```

## Development Roadmap

### Phase 1: Architecture Foundation

- Create project folder structure.
- Define system boundaries.
- Document agents, tools, APIs, workflows, and roadmap.
- Avoid implementation code.

### Phase 2: Backend Skeleton

- Add FastAPI application shell.
- Add configuration loading.
- Add Pydantic schemas.
- Add structured logging setup.
- Add health and readiness endpoints.
- Add test harness.

### Phase 3: Deterministic Tools

- Implement GitTool.
- Implement FileSystemTool.
- Implement SearchTool.
- Implement EnvironmentTool.
- Implement TerminalTool with command safety policy.
- Add unit tests for all tools.

### Phase 4: Repository Analysis

- Implement RepositoryAnalysisService.
- Detect languages, frameworks, package managers, databases, Docker support, CI/CD, and build tools.
- Persist analysis results.
- Add representative fixture repositories.

### Phase 5: Environment and Setup

- Implement requirement detection.
- Compare installed versions with required versions.
- Implement dependency installation.
- Implement run strategy selection.
- Capture logs and process metadata.

### Phase 6: Agents and LLM Integration

- Add PydanticAI integration.
- Implement RepositoryAgent, SetupAgent, EnvironmentAgent, DebuggerAgent, and MentorAgent.
- Use Gemini 2.5 Flash through a provider abstraction.
- Add prompt contracts and agent tests with mocked providers.

### Phase 7: Workflow Orchestration

- Implement onboarding workflow.
- Add workflow state persistence.
- Add cancellation and retry behavior.
- Emit live progress events.
- Keep workflow state compatible with future LangGraph migration.

### Phase 8: RAG

- Implement repository chunking.
- Add embeddings provider abstraction.
- Store vectors in ChromaDB.
- Implement repository Q&A with citations.

### Phase 9: Frontend

- Build terminal-inspired onboarding UI.
- Add GitHub URL submission.
- Add live progress timeline.
- Add log viewer.
- Add environment compatibility view.
- Add diagnosis and suggested fixes view.
- Add repository Q&A view.

### Phase 10: Production Hardening

- Add authentication boundary.
- Add workspace isolation.
- Add secrets redaction.
- Add rate limits.
- Add audit trails.
- Add Docker Compose development environment.
- Add CI pipeline.
- Add operational runbooks.

## Key Tradeoffs

- Plain Python workflows first keep the project approachable, but explicit workflow state preserves a clean path to LangGraph.
- Docker operations should initially go through TerminalTool to keep observability and safety consistent, but the Docker SDK may become useful for richer container metadata.
- PostgreSQL should store durable state, while runtime logs and cloned repositories can start on local disk during development.
- ChromaDB is suitable for local-first vector search, but the vector store should stay behind a service boundary so it can be replaced later.
- AI should explain and diagnose, while deterministic services own detection. This reduces hallucination risk and makes tests meaningful.
