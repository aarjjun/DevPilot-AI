# Release Readiness Audit

## Summary

DevPilot AI has been refactored into a CLI-first Python package using `src/devpilot`.

The previous Next.js dashboard source is no longer part of the product surface. The CLI owns setup, runtime orchestration, logging, history, provider auth, repository chat, diagnostics, and release self-tests.

## Removed Or Ignored Frontend Surface

- Next.js pages
- React components
- Hooks
- Frontend API wrappers
- Frontend CSS
- Frontend tests
- Frontend package metadata

No backend code depends on the removed frontend source.

Generated local frontend folders such as `frontend/node_modules` and `frontend/.next` are ignored.

## Reused Components

- Deterministic repository agent
- Setup strategy engine
- Tool layer
- Local security model
- Service manager
- Repository intelligence services
- Persistence models and repositories
- FastAPI API modules as optional local dashboard support

## Dependency Findings

- Core dependencies are required for the CLI, configuration, persistence, deterministic setup, and terminal UI.
- AI dependencies are optional provider extras.
- ChromaDB and tree-sitter are optional RAG extras.
- FastAPI and Uvicorn are optional dashboard extras.
- LangGraph is optional workflow orchestration.
- PostgreSQL driver is optional because the default local database is SQLite.

## Dependency Audit

- Core wheel install: no known vulnerabilities found.
- Development/all-extra environment: `chromadb 1.5.9` reports `PYSEC-2026-311`.
- `pip index versions chromadb` shows `1.5.9` is the latest available version, and `pip-audit` reports no fixed version.
- Release decision: keep ChromaDB out of the core install and keep it isolated to the optional `rag`/`all` extras until a fixed upstream release exists.

## Release Risks

- The package is alpha quality until cross-platform terminal spawning is validated on macOS and Linux.
- AI commands require optional provider extras and credentials.
- Repository setup quality depends on deterministic strategy coverage.
