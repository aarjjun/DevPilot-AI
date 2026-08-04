# Development

## Setup

```bash
python -m pip install -e ".[dev]"
```

## Checks

```bash
python -m ruff check .
python -m mypy
python -m pytest
python -m build
```

## Local CLI

```bash
devpilot version
devpilot self-test
devpilot setup https://github.com/aarjjun/LinkedInSpeak
```

## Boundaries

- Keep setup deterministic.
- Agents use tools.
- Tools never import agents.
- Runtime data belongs under `~/.devpilot/`.
