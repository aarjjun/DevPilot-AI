# Publishing

## Pre-release Checklist

```bash
python -m pip install -e ".[dev]"
python -m ruff check .
python -m mypy
python -m pytest
python -m build
python -m pip install --force-reinstall dist/devpilot_labs-*.whl
devpilot self-test
```

## Upload

```bash
twine check dist/*
twine upload dist/*
```

## Release Notes

- Update `CHANGELOG.md`
- Verify `src/devpilot/version.py`
- Verify `pyproject.toml` version
- Tag the release
