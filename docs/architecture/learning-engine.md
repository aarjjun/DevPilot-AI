# Learning Engine

DevPilot AI uses a local-first Learning Engine as long-term memory for repository setup. It does
not require multi-user accounts and does not call an LLM. The engine learns deterministic setup
facts from repository analysis and setup outcomes, then retrieves similar historical patterns before
future setup work.

## What Is Stored

Every repository analysis can update a learned stack pattern with:

- languages
- frameworks
- dependencies
- required tools
- required versions when detected
- environment variable names from `.env.example`, `.env.sample`, `.env`, and `.env.*`
- common startup commands
- common failures
- successful verified fixes
- execution time from setup workflow steps
- confidence score

Setup workflow results enrich the same memory with:

- install and run commands
- setup success/failure counts
- captured failure messages and relevant stderr lines
- total workflow execution time

## Storage

The engine stores aggregated memory in `learned_setup_patterns`.

User approval/rejection feedback is stored in `learned_suggestion_feedback`. Feedback is local-only
and adjusts the pattern confidence:

- approval increases confidence
- rejection decreases confidence

## Similarity

Similarity is deterministic. DevPilot builds stack tokens from languages, frameworks, dependencies,
and required tools. It compares the current repository tokens to previous learned patterns using
Jaccard similarity.

Suggestions are ranked by:

- learned pattern confidence
- stack similarity
- user feedback history

## API

- `POST /api/v1/repositories/analyze`
  - returns `project_info`
  - returns `learning_suggestions`
  - stores the current analysis after retrieving prior suggestions

- `POST /api/v1/repositories/learning/suggestions`
  - analyzes the local repository
  - retrieves similar prior knowledge

- `POST /api/v1/repositories/learning/feedback`
  - records `approved` or `rejected`
  - updates confidence score

## Example Suggestion

```text
I have previously configured a similar Next.js + FastAPI project.

The last successful setup required:
- node
- python
- npm

Environment variables:
- DATABASE_URL
- JWT_SECRET
- OPENAI_API_KEY
```

## Safety

The Learning Engine stores variable names, not secret values. It reads repository files through
workspace-validated API flows and does not execute commands.
