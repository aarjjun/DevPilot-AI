from pathlib import Path

from pydantic import BaseModel, Field


class ParsedRepositoryFile(BaseModel):
    """Text file accepted for repository intelligence indexing."""

    path: Path
    relative_path: Path
    content: str
    size_bytes: int


class RepositoryChunk(BaseModel):
    """Chunk of repository text with source metadata."""

    id: str
    path: Path
    content: str
    start_line: int
    end_line: int
    language: str | None = None
    chunk_type: str = "text"
    symbol_name: str | None = None
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class EmbeddedRepositoryChunk(BaseModel):
    """Repository chunk plus embedding vector."""

    chunk: RepositoryChunk
    embedding: list[float]


class RepositoryIndexResult(BaseModel):
    """Result returned after indexing a repository."""

    repository_path: Path
    collection_name: str
    parsed_file_count: int
    skipped_file_count: int
    chunk_count: int
    fingerprint: str | None = None
    updated: bool = True


class RetrievedRepositoryContext(BaseModel):
    """Context retrieved from the vector index."""

    chunk_id: str
    path: Path
    content: str
    start_line: int
    end_line: int
    distance: float | None = None
    language: str | None = None
    chunk_type: str | None = None
    symbol_name: str | None = None
    score: float | None = None


class RepositoryQuestionInput(BaseModel):
    """Question input for repository intelligence."""

    repository_path: Path
    question: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)
    language: str | None = None
    paths: list[str] = Field(default_factory=list)


class RepositoryAnswer(BaseModel):
    """Grounded answer to a repository question."""

    answer: str = Field(min_length=1)
    citations: list[RetrievedRepositoryContext] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class RepositorySearchFilters(BaseModel):
    """Filters supported by repository retrieval and code search."""

    language: str | None = None
    paths: list[str] = Field(default_factory=list)
    chunk_types: list[str] = Field(default_factory=list)


class RepositorySearchRequest(BaseModel):
    repository_path: Path
    query: str = Field(min_length=1)
    top_k: int = Field(default=10, ge=1, le=50)
    filters: RepositorySearchFilters = Field(default_factory=RepositorySearchFilters)


class RepositorySearchResult(BaseModel):
    query: str
    contexts: list[RetrievedRepositoryContext]
    lexical_matches: int
    vector_matches: int


class RepositoryArchitectureExplanation(BaseModel):
    repository_path: Path
    languages: list[str]
    frameworks: list[str]
    entrypoints: list[Path]
    major_directories: list[Path]
    explanation: str
    citations: list[RetrievedRepositoryContext] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class RepositoryFlowExplanation(BaseModel):
    repository_path: Path
    flow_type: str
    explanation: str
    citations: list[RetrievedRepositoryContext] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class DependencyItem(BaseModel):
    name: str
    source_file: Path
    ecosystem: str
    version_constraint: str | None = None
    dependency_type: str = "runtime"


class DependencyAnalysis(BaseModel):
    repository_path: Path
    package_managers: list[str]
    dependencies: list[DependencyItem]
    dev_dependencies: list[DependencyItem]
    source_files: list[Path]


class RetrievalBenchmarkCase(BaseModel):
    query: str = Field(min_length=1)
    expected_paths: list[str] = Field(default_factory=list)
    language: str | None = None


class RetrievalBenchmarkResult(BaseModel):
    repository_path: Path
    case_count: int
    average_latency_ms: float
    average_recall_at_k: float
    cases: list[dict[str, str | float | int | bool]]
