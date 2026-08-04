# PyPI Release Maintenance Guide

This guide explains how to edit the DevPilot Labs PyPI page, prepare new versions, and publish updates.

Package name on PyPI:

```text
devpilot-labs
```

CLI command installed for users:

```text
devpilot
```

That means users install with:

```powershell
pip install devpilot-labs
```

But run:

```powershell
devpilot
```

## PyPI Page Fields

Most PyPI project details come from files in this repository. To change the public PyPI page, edit the source files locally, rebuild the package, and upload a new version.

## Package Name

Edit:

```text
pyproject.toml
```

Field:

```toml
[project]
name = "devpilot-labs"
```

Important:

- Do not change this casually after publishing.
- If the name changes, users must install a different package.
- The CLI command can remain `devpilot` even if the package name is `devpilot-labs`.

## Version

Edit:

```text
pyproject.toml
src/devpilot/version.py
CHANGELOG.md
```

In `pyproject.toml`:

```toml
version = "0.2.0"
```

In `src/devpilot/version.py`:

```python
__version__ = "0.2.0"
```

In `CHANGELOG.md`, add a new section:

```md
## 0.2.0 - 2026-08-04

### Added
- New feature description.

### Fixed
- Bug fix description.
```

Important:

- PyPI versions are permanent.
- You cannot upload the same version twice.
- If upload succeeds for `0.2.0`, the next release must be `0.2.1`, `0.3.0`, or higher.

## Short Description

Edit:

```text
pyproject.toml
```

Field:

```toml
description = "CLI-first local AI developer environment setup assistant."
```

This appears near the top of the PyPI page.

## Long Description

Edit:

```text
README.md
```

Configured by:

```toml
readme = "README.md"
```

PyPI renders this README as the main project description.

Recommended README sections:

- Overview
- Features
- Installation
- Quick Start
- CLI Commands
- Supported Providers
- Supported Frameworks
- Configuration
- Troubleshooting
- Contributing
- License

## Authors And Maintainers

Edit:

```text
pyproject.toml
```

Fields:

```toml
authors = [{ name = "Arjun A" }]
maintainers = [{ name = "Arjun A" }]
```

You can add email addresses if wanted:

```toml
authors = [{ name = "Arjun A", email = "you@example.com" }]
```

## Project Links

Edit:

```text
pyproject.toml
```

Fields:

```toml
[project.urls]
Homepage = "https://github.com/aarjjun/DevPilot-AI"
Repository = "https://github.com/aarjjun/DevPilot-AI"
Documentation = "https://github.com/aarjjun/DevPilot-AI/tree/main/docs"
Issues = "https://github.com/aarjjun/DevPilot-AI/issues"
```

These links appear on the PyPI sidebar.

## Keywords

Edit:

```text
pyproject.toml
```

Field:

```toml
keywords = ["cli", "developer-tools", "ai", "setup", "automation", "dev-environment"]
```

Use keywords people may search for.

## Classifiers

Edit:

```text
pyproject.toml
```

Field:

```toml
classifiers = [
    "Development Status :: 3 - Alpha",
    "Environment :: Console",
    "Intended Audience :: Developers",
    "Operating System :: OS Independent",
    "Programming Language :: Python :: 3",
    "Programming Language :: Python :: 3.12",
    "Programming Language :: Python :: 3.13",
    "Topic :: Software Development",
    "Topic :: System :: Installation/Setup",
]
```

Useful development status values:

```text
Development Status :: 3 - Alpha
Development Status :: 4 - Beta
Development Status :: 5 - Production/Stable
```

## License

Edit:

```text
LICENSE
pyproject.toml
```

Current setting:

```toml
license = "MIT"
license-files = ["LICENSE"]
```

If you change the license, update both files carefully.

## Dependencies

Edit:

```text
pyproject.toml
```

Core dependencies:

```toml
dependencies = [
    "pydantic>=2.11.0,<3.0.0",
    "rich>=13.9.0,<15.0.0",
    "typer>=0.15.0,<1.0.0",
]
```

Optional dependencies:

```toml
[project.optional-dependencies]
gemini = [
    "pydantic-ai-slim[google]>=2.0.0,<3.0.0",
    "google-genai>=1.16.0,<3.0.0",
]
```

Users install optional extras like this:

```powershell
pip install "devpilot-labs[gemini]"
pip install "devpilot-labs[all]"
```

## Console Command

Edit:

```text
pyproject.toml
```

Field:

```toml
[project.scripts]
devpilot = "devpilot.cli.main:main"
```

This creates the terminal command:

```powershell
devpilot
```

Do not change this unless you want users to run a different command.

## Release Versioning

Use semantic versioning:

```text
MAJOR.MINOR.PATCH
```

Examples:

```text
0.1.1  bug fix
0.2.0  new feature
1.0.0  first stable release
2.0.0  breaking change
```

Recommended early-stage flow:

```text
0.1.0  first public release
0.1.1  release bug fixes
0.2.0  add major CLI improvements
0.3.0  improve repository intelligence
1.0.0  stable release
```

## Full Release Checklist

Run these from the repository root:

```powershell
cd "C:\Users\sachu\OneDrive\Documents\DevPilot AI"
```

Run tests:

```powershell
python -m ruff check .
python -m mypy
python -m pytest
```

Clean old builds:

```powershell
Remove-Item -Recurse -Force dist, build -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force src\devpilot_labs.egg-info -ErrorAction SilentlyContinue
```

Build:

```powershell
python -m build
```

Verify:

```powershell
python -m twine check dist\*
```

Install locally:

```powershell
python -m venv .release-test
.\.release-test\Scripts\Activate.ps1
pip install --force-reinstall dist\devpilot_labs-0.2.0-py3-none-any.whl
devpilot version
devpilot self-test
```

Upload:

```powershell
$env:TWINE_USERNAME="__token__"
$env:TWINE_PASSWORD="PASTE_NEW_FULL_PYPI_TOKEN_HERE"

python -m twine upload dist\*
```

## Important Token Rules

Use PyPI API tokens, not account passwords.

Correct Twine username:

```powershell
$env:TWINE_USERNAME="__token__"
```

Incorrect:

```powershell
$env:TWINE_USERNAME="**token**"
```

Token rules:

- Tokens start with `pypi-`.
- Do not paste tokens into chats, docs, GitHub issues, or source files.
- If a token is exposed, revoke it immediately.
- For the first upload of a new project, use an account-scoped token.
- After the project exists, create a project-scoped token for safer future releases.

## Publishing A New Version

Example: release `0.2.0`.

Step 1: edit `pyproject.toml`.

```toml
version = "0.2.0"
```

Step 2: edit `src/devpilot/version.py`.

```python
__version__ = "0.2.0"
```

Step 3: update `CHANGELOG.md`.

```md
## 0.2.0 - 2026-08-04

### Added
- Improved setup workflow.

### Fixed
- Fixed CLI runtime issue.
```

Step 4: run validation.

```powershell
python -m ruff check .
python -m mypy
python -m pytest
```

Step 5: build.

```powershell
python -m build
python -m twine check dist\*
```

Step 6: upload.

```powershell
python -m twine upload dist\*
```

Step 7: verify public install.

```powershell
pip install --upgrade devpilot-labs
devpilot version
```

Expected:

```text
0.2.0
```

## If Upload Fails

### 403 Username/Password Authentication Is No Longer Supported

Cause:

- `TWINE_USERNAME` is wrong.

Fix:

```powershell
$env:TWINE_USERNAME="__token__"
```

### 403 User Is Not Allowed To Upload

Cause:

- Package name is owned by another PyPI account.
- Token is scoped to another project.
- You are using the wrong PyPI account.

Fix:

- Confirm the package name.
- Use the correct account.
- Use an account-scoped token for first upload.
- Use a project-scoped token after the package exists.

### File Already Exists

Cause:

- You already uploaded this exact version.

Fix:

- Bump the version.
- Rebuild.
- Upload the new version.

## After Release

Check the PyPI page:

```text
https://pypi.org/project/devpilot-labs/
```

Test install:

```powershell
pip install --upgrade devpilot-labs
devpilot version
```

Create a GitHub release with:

- Version number
- Changelog summary
- Install command
- Highlights
- Known issues

## Recommended Next Release Flow

For every future release:

1. Make code/docs changes.
2. Update version in `pyproject.toml`.
3. Update version in `src/devpilot/version.py`.
4. Update `CHANGELOG.md`.
5. Run quality checks.
6. Clean old build artifacts.
7. Build package.
8. Run Twine check.
9. Upload to PyPI.
10. Verify with `pip install --upgrade devpilot-labs`.

