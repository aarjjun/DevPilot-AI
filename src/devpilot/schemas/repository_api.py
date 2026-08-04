from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput
from devpilot.schemas.learning import (
    LearnedSuggestion,
    LearningFeedbackRequest,
    LearningFeedbackResponse,
    LearningSuggestionRequest,
    LearningSuggestionResponse,
)
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_intelligence import (
    DependencyAnalysis,
    RepositoryAnswer,
    RepositoryArchitectureExplanation,
    RepositoryFlowExplanation,
    RepositoryIndexResult,
    RepositorySearchFilters,
    RepositorySearchResult,
    RetrievalBenchmarkCase,
    RetrievalBenchmarkResult,
)
from devpilot.schemas.setup_workflow import SetupWorkflowResult


class AnalyzeRepositoryRequest(BaseModel):
    repository_path: Path


class StartSetupRequest(BaseModel):
    repository_url: str = Field(min_length=1)
    branch: str | None = Field(default=None, max_length=255)
    require_human_approval: bool = False

    @field_validator("repository_url")
    @classmethod
    def validate_github_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
            raise ValueError("Repository URL must be an HTTPS github.com URL.")

        path_parts = [part for part in parsed.path.split("/") if part]
        if len(path_parts) < 2:
            raise ValueError("Repository URL must include an owner and repository name.")

        return value

    @field_validator("branch")
    @classmethod
    def validate_branch(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if any(char in value for char in [" ", "\t", "\n", "\r", "~", "^", ":", "?", "*", "["]):
            raise ValueError("Branch contains unsupported characters.")
        if value.startswith(("-", "/")) or value.endswith(("/", ".")) or ".." in value:
            raise ValueError("Branch is not a safe Git ref name.")
        return value


class SetupRunSummary(BaseModel):
    run_id: str
    result: SetupWorkflowResult


class SetupRunStartResponse(BaseModel):
    run_id: str
    status: str
    message: str


class SetupRunPhase(BaseModel):
    name: str
    label: str
    status: str
    description: str
    estimate: str
    message: str | None = None
    duration_ms: float | None = None


class SetupRunProgress(BaseModel):
    run_id: str
    status: str
    repository_url: str
    current_phase: str | None = None
    percent_complete: int
    elapsed_seconds: float
    estimated_total_seconds: int
    phases: list[SetupRunPhase]
    result: SetupWorkflowResult | None = None
    error: str | None = None


class RepositoryQuestionRequest(BaseModel):
    repository_path: Path
    question: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)
    language: str | None = None
    paths: list[str] = Field(default_factory=list)


class RepositoryIndexRequest(BaseModel):
    repository_path: Path
    allow_secret_indexing: bool = False
    force: bool = False


class RepositoryPathRequest(BaseModel):
    repository_path: Path


class RepositorySearchApiRequest(BaseModel):
    repository_path: Path
    query: str = Field(min_length=1)
    top_k: int = Field(default=10, ge=1, le=50)
    filters: RepositorySearchFilters = Field(default_factory=RepositorySearchFilters)


class RetrievalBenchmarkRequest(BaseModel):
    repository_path: Path
    cases: list[RetrievalBenchmarkCase] = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class DebuggerRequest(DebuggerInput):
    """API request body for debugger diagnosis."""


class DebuggerResponse(BaseModel):
    diagnosis: DebuggerDiagnosis


class RepositoryQuestionResponse(BaseModel):
    answer: RepositoryAnswer


class RepositoryIndexResponse(BaseModel):
    index: RepositoryIndexResult


class RepositoryAnalysisResponse(BaseModel):
    project_info: ProjectInfo
    learning_suggestions: list[LearnedSuggestion] = Field(default_factory=list)


class RepositorySearchApiResponse(BaseModel):
    result: RepositorySearchResult


class RepositoryArchitectureResponse(BaseModel):
    architecture: RepositoryArchitectureExplanation


class RepositoryFlowResponse(BaseModel):
    flow: RepositoryFlowExplanation


class DependencyAnalysisResponse(BaseModel):
    analysis: DependencyAnalysis


class RetrievalBenchmarkResponse(BaseModel):
    benchmark: RetrievalBenchmarkResult


class LearningSuggestionsApiRequest(LearningSuggestionRequest):
    """API request for learning suggestions."""


class LearningFeedbackApiRequest(LearningFeedbackRequest):
    """API request for learning feedback."""


class LearningSuggestionsApiResponse(LearningSuggestionResponse):
    """API response for learning suggestions."""


class LearningFeedbackApiResponse(LearningFeedbackResponse):
    """API response for learning feedback."""
