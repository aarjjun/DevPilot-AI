# Persistence Layer

DevPilot AI is local-first desktop software. The persistence layer is designed for one local operator, not multi-user SaaS tenancy. PostgreSQL is the source of durable application memory, while ChromaDB remains the vector index for embedded repository chunks.

## Design Rules

- API handlers depend on `RepositoryService`, never SQLAlchemy models or sessions directly.
- SQLAlchemy models live under `backend/app/db`.
- Request-scoped sessions are provided by FastAPI dependency injection.
- Alembic owns schema creation and evolution for PostgreSQL deployments.
- Tests use SQLite in memory as a fast local substitute for repository-pattern and API behavior.
- Flexible AI payloads are stored as JSON, but durable memory concepts have first-class tables.

## Stored Memory

- Repository history: `repositories`, `repository_analyses`, `repository_clone_events`.
- Setup history: `setup_runs`.
- Workflow executions: `workflow_executions`, `workflow_step_executions`.
- Agent execution history: `agent_executions`.
- Error history: `error_history`.
- Previous fixes: `previous_fixes`.
- AI conversations: `ai_conversations`, `ai_conversation_messages`.
- AI decisions: `ai_decisions`.
- Learned setup patterns: `learned_setup_patterns`.
- User preferences: `user_preferences`.
- Command history: `command_history`.
- Execution logs: `log_entries`.
- Vector index metadata: `embedding_indexes`, `embedding_chunk_metadata`.

## Repository Pattern

`RepositoryService` is the persistence boundary used by API routes and orchestration services. It records setup results, repository analyses, embedding metadata, AI interactions, preferences, command history, errors, and learned setup patterns. This keeps SQLAlchemy out of API handlers and leaves room to split into smaller repositories later without changing route contracts.

## Migration Commands

```powershell
cd backend
$env:DEVPILOT_DATABASE_URL="postgresql+psycopg://devpilot:devpilot@localhost:5432/devpilot"
.\.venv\Scripts\alembic.exe upgrade head
```

Generate a future migration after model changes:

```powershell
cd backend
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe change"
```

## ER Diagram

```mermaid
erDiagram
    repositories ||--o{ repository_analyses : has
    repositories ||--o{ repository_clone_events : has
    repositories ||--o{ setup_runs : has
    repositories ||--o{ workflow_executions : has
    repositories ||--o{ embedding_indexes : has
    repositories ||--o{ ai_conversations : has
    repositories ||--o{ ai_interactions : has
    repositories ||--o{ ai_decisions : has
    repositories ||--o{ previous_fixes : has
    repositories ||--o{ learned_setup_patterns : learns
    workflow_executions ||--o{ workflow_step_executions : contains
    workflow_executions ||--o{ agent_executions : runs
    workflow_executions ||--o{ command_history : records
    workflow_executions ||--o{ log_entries : emits
    workflow_executions ||--o| setup_runs : backs
    workflow_executions ||--o{ error_history : records
    setup_runs ||--o{ log_entries : captures
    setup_runs ||--o{ error_history : records
    agent_executions ||--o{ ai_interactions : produces
    agent_executions ||--o{ ai_decisions : makes
    agent_executions ||--o{ error_history : records
    ai_conversations ||--o{ ai_conversation_messages : contains
    embedding_indexes ||--o{ embedding_chunk_metadata : tracks
    error_history ||--o{ previous_fixes : informs
```
