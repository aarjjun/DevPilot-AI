# Contributing

## Development Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Checks

```powershell
python -m ruff check .
python -m mypy
python -m pytest
python -m build
python -m twine check dist/*
```

## Architecture Rules

- The CLI is the primary product surface.
- Agents must use tools and must not execute shell commands directly.
- Tools must be deterministic, independently testable, and return structured models.
- AI must not replace deterministic repository, environment, or setup detection.
- Frontend code should not be reintroduced unless it is clearly optional and has no business logic.
