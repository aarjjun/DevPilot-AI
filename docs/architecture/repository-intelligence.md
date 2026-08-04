# Repository Intelligence

DevPilot repository intelligence is a local-first indexing and retrieval system for cloned
repositories. It parses source files, creates source-grounded chunks, embeds them with Gemini,
stores vectors in ChromaDB, and exposes grounded chat, search, flow explanation, and dependency
analysis through FastAPI.

## Data Flow

```mermaid
flowchart TD
    A["Repository path"] --> B["Workspace path validation"]
    B --> C["Secret scan before indexing"]
    C --> D["Parse repository"]
    D --> E["Tree-sitter structural chunking"]
    E --> F["Gemini embeddings"]
    F --> G["ChromaDB collection"]
    G --> H["Hybrid retrieval"]
    H --> I["Repository chat and explanations"]
```

## Parsing

The parser ignores generated and dependency directories:

- `.git`
- `node_modules`
- `dist`
- `build`
- `coverage`
- `cache`
- `.cache`

Binary files are skipped by extension and null-byte detection. Supported source files are mapped to
tree-sitter languages by extension. If a grammar is unavailable, DevPilot falls back to bounded
line-based chunks with line metadata.

## Chunking

Tree-sitter chunks prefer structural units such as functions, classes, methods, interfaces,
declarations, and exports. Every chunk stores:

- path
- start and end line
- language
- chunk type
- symbol name when available
- repository root metadata

Large structural nodes are split with overlap to keep retrieval context bounded.

## Index Updates

Every index operation computes a repository fingerprint from accepted file paths, sizes, and content
hashes. If the fingerprint has not changed, embedding generation is skipped. If it changed, the
repository rows in the Chroma collection are replaced before new chunks are inserted, preventing
stale retrieval results after file deletion or movement.

## Retrieval

Hybrid retrieval combines:

- vector similarity from ChromaDB
- deterministic lexical search over parsed chunks
- metadata filters for language, path, and chunk type

Repository chat uses retrieved context only. The PydanticAI prompt explicitly requires answers to
cite supplied chunks and lower confidence when context is incomplete.

## Explanations

Architecture, authentication flow, and API flow explanations are source-grounded. Deterministic
repository analysis detects languages, frameworks, package managers, Docker, CI/CD, and build
systems. Flow explanations search for relevant terms and return cited chunks rather than relying on
outside knowledge.

## Dependency Analysis

Dependency analysis reads local manifests:

- `package.json`
- `pyproject.toml`
- `requirements.txt`

It separates runtime and development dependencies where the ecosystem provides that distinction.

## Evaluation

The retrieval benchmark accepts query cases with expected paths and reports:

- average latency
- recall@k
- per-case pass/fail

Unit and API tests use fake embedding/vector services so they are deterministic and do not require
Gemini or Chroma network access.
