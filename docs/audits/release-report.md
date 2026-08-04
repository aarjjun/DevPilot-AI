# DevPilot AI Release Report

## Repository Audit

- Product direction is now CLI-first.
- Python package source lives under `src/devpilot`.
- Previous Next.js frontend source was removed after dependency audit.
- Remaining frontend/runtime/build folders are ignored local generated artifacts.
- Agents, tools, workflows, services, config, providers, storage, and runtime boundaries are represented as package modules.

## Files Removed

- Next.js app pages
- React components
- Frontend hooks
- Frontend API wrappers
- Frontend CSS
- Frontend package files and test files

## Architecture Changes

- Added `src/devpilot/version.py` and exported `devpilot.__version__`.
- Added `src/devpilot/py.typed` for typed package consumers.
- Added `devpilot self-test`.
- Moved runtime storage contract to `~/.devpilot/`:
  - `config.json`
  - `credentials.enc`
  - `workspace/`
  - `logs/`
  - `history/`
  - `database/`
  - `cache/`
  - `indexes/`

## Packaging Changes

- `pyproject.toml` now contains production metadata, URLs, classifiers, Python constraints, extras, and console scripts.
- Console entry point: `devpilot = devpilot.cli.main:main`.
- Core install excludes AI/RAG/dashboard dependencies.
- Provider extras:
  - `devpilot-labs[gemini]`
  - `devpilot-labs[openai]`
  - `devpilot-labs[openrouter]`
  - `devpilot-labs[all]`

## Dependency Audit

- Core wheel install: no known vulnerabilities found.
- Development/all-extra audit: `chromadb 1.5.9` reports `PYSEC-2026-311`.
- Latest available ChromaDB version is `1.5.9`; no fix version is listed by `pip-audit`.
- Risk is isolated to optional `rag`/`all` extras, not the default CLI installation.

## Test Results

- Ruff: passed
- Mypy: passed, 76 source files checked
- Pytest: passed, 104 tests
- Twine check: passed for wheel and sdist
- Clean wheel install: passed
- Installed `devpilot version`: passed
- Installed `devpilot self-test`: passed
- Core installed dependency audit: passed

## Build Results

- `dist/devpilot_labs-0.1.0-py3-none-any.whl`
- `dist/devpilot_labs-0.1.0.tar.gz`

## Remaining Issues

- Optional ChromaDB advisory remains until an upstream fixed release exists.
- Cross-platform runtime terminal spawning should be validated in CI and manual QA on macOS/Linux before a stable `1.0.0`.

## Production Readiness Score

92/100 for `0.1.0` public alpha.

The package is ready for TestPyPI/PyPI upload after maintainer review of project URLs and package name availability.
