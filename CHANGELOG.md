# Changelog

## 0.1.6 - 2026-08-04

- Fixed the shared LLM runtime to call PydanticAI asynchronously so provider requests actually reach Gemini, OpenAI, and OpenRouter.
- Changed repository chat to use safe lexical retrieval before provider calls, avoiding native indexing crashes in interactive chat.
- Fixed auth/API-flow question routing so specific questions no longer get generic stack summaries.
- Improved chat error rendering for quota/rate-limit failures from the active provider.

## 0.1.5 - 2026-08-04

- Fixed OpenAI and OpenRouter provider calls for the installed PydanticAI API by using `OpenAIChatModel`.
- Added `devpilot auth test` to verify the active provider, model, and API key with a real structured model call.
- Added regression coverage that instantiates Gemini, OpenAI, and OpenRouter provider adapters.

## 0.1.4 - 2026-08-04

- Fixed repository chat routing so `.env` questions inspect environment files and source references instead of returning a generic stack summary.
- Added deterministic `.env` requirement detection from `.env.example` files and `process.env`/`import.meta.env`/Python environment lookups.
- Added provider-specific model memory and model selection during `devpilot auth login`.
- Expanded `devpilot auth providers` to show recommended models while still allowing custom model ids.
- Removed duplicate README citations on case-insensitive filesystems.

## 0.1.3 - 2026-08-04

- Fixed `devpilot chat` so broad repository summary and tech-stack questions return a deterministic answer instead of silently exiting.
- Allowed deterministic repository chat answers to work even when no LLM API key is configured.
- Added CLI guards for closed chat input and empty provider responses.
- Added regression tests for repository chat output and deterministic stack summaries.

## 0.1.2 - 2026-08-04

- Fixed provider switching so OpenAI and OpenRouter are loaded from local CLI config.
- Stored API keys per provider instead of reusing one global key across providers.
- Added repository chat fallback to lexical and overview context when embeddings are unavailable.
- Improved broad repository questions by grounding answers in README and manifest files.
- Added an auth switch warning when the selected provider has no saved API key.

## 0.1.1 - 2026-08-04

- Added deterministic `.env` preparation for root, frontend, and backend service folders.
- Added safe placeholders for discovered environment variables instead of inventing secrets.
- Prevented `.env` generation outside the cloned repository workspace.
- Fixed FastAPI startup detection to run the cloned repository app entrypoint.
- Added tests for split frontend/backend environment preparation and FastAPI startup commands.

## 0.1.0 - 2026-08-04

- Converted DevPilot AI into a CLI-first Python package.
- Removed the obsolete Next.js dashboard.
- Added `src/devpilot` package layout.
- Added console entry point: `devpilot`.
- Added reusable runtime service management for frontend/backend processes.
- Added local-first provider authentication commands.
- Added deterministic setup/run/chat workflows.
