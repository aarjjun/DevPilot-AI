# Production AI Layer

DevPilot AI uses PydanticAI with Gemini 2.5 Flash for structured, grounded AI behavior. Deterministic tools still own repository inspection, environment probing, command execution, filesystem access, Git operations, and retrieval. AI agents never execute system commands directly.

## Agents

- `RepositoryAIAgent`: explains repository structure from deterministic `ProjectInfo` and retrieved repository chunks.
- `SetupAgent`: recommends setup strategy from project facts, environment facts, and learned setup patterns.
- `EnvironmentAIAgent`: explains local compatibility and remediation from `EnvironmentTool` output.
- `DebuggerAgent`: diagnoses failures from supplied logs, project summary, and environment information.
- `MentorAgent`: teaches the developer how the repository works from retrieved repository context.

## Runtime Guarantees

- All agents use PydanticAI structured output models.
- Gemini model is configured by `DEVPILOT_GEMINI_MODEL`, defaulting to `gemini-2.5-flash`.
- Retry count is configured by `DEVPILOT_AI_RETRIES`.
- Total token budget is configured by `DEVPILOT_AI_TOTAL_TOKENS_LIMIT`.
- Every production AI response includes latency, model name, fallback state, and token accounting.
- Fallback outputs are low-confidence and explicitly state that the provider path failed.
- Prompt templates repeat grounding rules: reason only from supplied context and never invent files, commands, versions, services, or ports.

## Context Management

`RepositoryContextManager` caps retrieved repository chunks by count and character budget before prompting. This prevents unbounded context growth and reduces token spend. Agents cite repository paths when answers depend on repository context.

## Tool Boundary

AI agents receive tool outputs as context and may expose pure PydanticAI tools that return already-supplied facts. They do not call `subprocess`, raw shell APIs, GitPython, or direct filesystem functions. Local execution remains behind the secured Tool layer.

## Memory

Conversation memory and decisions are persisted through the persistence layer:

- repository Q&A records `AIConversation`, messages, and `AIInteraction`
- debugger output records `AIInteraction`, `AIDecision`, and candidate `PreviousFix`
- setup runs become `LearnedSetupPattern` records after successful execution

## Evaluation

Evaluation tests live under `backend/tests/evaluation`. They verify:

- prompts include supplied repository context
- tools are passed into agents
- fallback behavior is low-confidence
- token usage metadata is preserved
- fake-runtime latency benchmark remains below the local threshold

Run:

```powershell
cd backend
.\.venv\Scripts\python -m pytest tests\evaluation
```
