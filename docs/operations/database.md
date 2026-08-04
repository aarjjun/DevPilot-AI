# Database Operations

DevPilot AI uses PostgreSQL for durable local memory.

## Local Database

Expected default connection:

```text
postgresql+psycopg://devpilot:devpilot@localhost:5432/devpilot
```

Override it with:

```powershell
$env:DEVPILOT_DATABASE_URL="postgresql+psycopg://user:password@localhost:5432/devpilot"
```

## Migrations

Apply schema migrations:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
```

Create a new migration after SQLAlchemy model changes:

```powershell
cd backend
.\.venv\Scripts\alembic.exe revision --autogenerate -m "short description"
```

## Test Strategy

Integration tests create an in-memory SQLite schema from SQLAlchemy metadata. This validates mappings and repository behavior quickly without requiring a local PostgreSQL service in CI-like desktop runs. PostgreSQL remains the production target and is represented by Alembic migrations plus the default `DEVPILOT_DATABASE_URL`.
