# Frontend Dependency Audit

Date: 2026-08-04

## Decision

DevPilot AI is now a CLI-first developer tool. The existing Next.js frontend is not required for the primary product experience and should be removed from the distributable package.

The FastAPI API layer remains useful as an optional local programmatic interface and for existing tests, but the React dashboard is no longer a product dependency.

## Backend Dependency Check

No backend Python module imports or executes code from `frontend/`.

The only backend references to frontend concepts are generic runtime concepts such as `frontend` service roles, expected app ports, and CORS defaults. These are part of DevPilot's ability to run user repositories and are not dependencies on the old dashboard.

## Frontend Files Audited

### Pages

- `frontend/app/page.tsx`
- `frontend/app/repository-setup/page.tsx`
- `frontend/app/live-logs/page.tsx`
- `frontend/app/architecture/page.tsx`
- `frontend/app/repository-chat/page.tsx`
- `frontend/app/history/page.tsx`
- `frontend/app/settings/page.tsx`
- `frontend/app/layout.tsx`

These pages duplicate CLI workflows or display local API data that is now available through CLI commands such as `devpilot setup`, `devpilot run`, `devpilot ps`, `devpilot logs`, `devpilot history`, `devpilot explain`, and `devpilot chat`.

### Components

- `frontend/components/app-shell.tsx`
- `frontend/components/architecture-map.tsx`
- `frontend/components/health-status.tsx`
- `frontend/components/log-viewer.tsx`
- `frontend/components/metric-grid.tsx`
- `frontend/components/page-header.tsx`
- `frontend/components/setup-phase-panel.tsx`
- `frontend/components/setup-timeline.tsx`
- `frontend/components/ui/*`

These components are only consumed by the old Next.js pages.

### API Wrappers

- `frontend/lib/api.ts`

This wrapper targets backend dashboard endpoints but is only imported by frontend pages/components.

### Styling And Configuration

- `frontend/app/globals.css`
- `frontend/tailwind.config.ts`
- `frontend/postcss.config.mjs`
- `frontend/components.json`
- `frontend/eslint.config.mjs`
- `frontend/next.config.ts`
- `frontend/tsconfig.json`
- `frontend/next-env.d.ts`
- `frontend/package.json`
- `frontend/package-lock.json`

These files configure the removed Next.js dashboard only.

### Hooks, State Management, Assets, Utilities

- No standalone frontend hooks directory was present.
- No frontend state-management library or store was present.
- No frontend asset directory was present.
- `frontend/lib/utils.ts` is only a frontend utility for UI class composition.

## Removal Scope

Remove:

- The entire `frontend/` directory.

Keep:

- Python CLI.
- Deterministic agents, workflows, tools, runtime process manager, providers, storage/persistence, FastAPI local API, Alembic migrations, tests, and documentation.

## Follow-Up

Documentation that still describes the old web-first/dashboard-first architecture should be updated to mark the web dashboard as removed or historical.
