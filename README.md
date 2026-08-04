# DevPilot AI

DevPilot AI is a CLI-first local developer environment setup assistant.

It clones unfamiliar repositories, detects the stack deterministically, installs dependencies, starts services in managed terminals, captures logs, and uses AI only for explanations, repository chat, and debugging help.

## Features

- `devpilot setup <github-url>` for end-to-end repository onboarding
- Deterministic detection for languages, frameworks, package managers, Docker, CI/CD, databases, and monorepos
- Managed service runtime for frontend, backend, database, workers, and queues
- Local-first configuration under `~/.devpilot/`
- Provider-independent AI layer with Gemini, OpenAI, and OpenRouter support
- Repository intelligence with chunking, embeddings, ChromaDB retrieval, and grounded chat
- Local security controls for command risk, workspace isolation, path protection, and audit logs

## Installation

```bash
pip install devpilot-labs
```

Recommended full install:

```bash
pip install "devpilot-labs[all]"
```

With `uv`:

```bash
uv tool install "devpilot-labs[all]"
```

For local development:

```bash
python -m pip install -e ".[dev]"
```

## Quick Start

```bash
devpilot auth login
devpilot setup https://github.com/aarjjun/LinkedInSpeak
devpilot ps
devpilot logs frontend
devpilot chat
```

## CLI Commands

| Command | Purpose |
| --- | --- |
| `devpilot` | Show the command map |
| `devpilot setup <url>` | Clone, analyze, install, start, and report |
| `devpilot run [path]` | Start services for an already setup repository |
| `devpilot analyze <path>` | Deterministically inspect a repository |
| `devpilot chat [path]` | Ask grounded repository questions |
| `devpilot explain [path]` | Explain repository architecture |
| `devpilot doctor` | Check local tools and readiness |
| `devpilot self-test` | Verify package, storage, tools, provider, and network |
| `devpilot ps` | Show managed services |
| `devpilot logs [service]` | Show setup or service logs |
| `devpilot stop [service]` | Stop managed services |
| `devpilot auth login` | Select provider and save an API key securely |
| `devpilot auth status` | Show active provider and credential status |
| `devpilot auth switch` | Switch active provider |
| `devpilot auth logout` | Remove saved credentials |
| `devpilot about` | Show project and author information |
| `devpilot version` | Print the semantic version |
| `devpilot update` | Show update instructions |

## Configuration

DevPilot stores local user data outside the installed package:

```text
~/.devpilot/
  config.json
  credentials.enc
  workspace/
  logs/
  history/
  database/
  cache/
  indexes/
```

API keys are never written into repositories.

## Supported Providers

- Gemini: `pip install "devpilot-labs[gemini]"`
- OpenAI: `pip install "devpilot-labs[openai]"`
- OpenRouter: `pip install "devpilot-labs[openrouter]"`
- Everything: `pip install "devpilot-labs[all]"`

## Supported Frameworks

DevPilot uses deterministic strategies for common Python, Node.js, Docker, and compiled-language projects, including FastAPI, Flask, Django, React, Vite, Next.js, Express, Spring Boot, Go, Rust, .NET, Docker Compose, and workspace-style monorepos.

## Architecture

```text
CLI
  -> Workflows
  -> Agents
  -> Tools
  -> Operating System
```

The CLI is the product. Any local API/dashboard code is optional visualization and must not contain setup business logic.

## Development

```bash
python -m pip install -e ".[dev]"
python -m ruff check .
python -m mypy
python -m pytest
python -m build
```

## Troubleshooting

Run:

```bash
devpilot self-test
devpilot doctor
devpilot logs
```

If AI commands fail, check:

```bash
devpilot auth status
devpilot auth switch
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
