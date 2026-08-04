from pathlib import Path

from pydantic import BaseModel, Field

from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_intelligence import RetrievedRepositoryContext
from devpilot.schemas.setup_workflow import EnvironmentCheckResult


class TokenUsage(BaseModel):
    """Token and request accounting for one AI run."""

    requests: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class AgentRunMetadata(BaseModel):
    """Production metadata returned with AI outputs."""

    agent_name: str
    model: str
    latency_ms: float
    usage: TokenUsage = Field(default_factory=TokenUsage)
    fallback_used: bool = False


class RepositoryInsightInput(BaseModel):
    repository_path: Path
    project_info: ProjectInfo
    contexts: list[RetrievedRepositoryContext] = Field(default_factory=list)
    question: str | None = None


class RepositoryInsight(BaseModel):
    summary: str = Field(min_length=1)
    architecture_notes: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    citations: list[RetrievedRepositoryContext] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class SetupAgentInput(BaseModel):
    project_info: ProjectInfo
    environment: EnvironmentCheckResult | None = None
    learned_patterns: list[str] = Field(default_factory=list)
    repository_context: list[RetrievedRepositoryContext] = Field(default_factory=list)


class SetupAgentOutput(BaseModel):
    setup_strategy: str = Field(min_length=1)
    install_guidance: list[str] = Field(default_factory=list)
    run_guidance: list[str] = Field(default_factory=list)
    approval_risks: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class EnvironmentAgentInput(BaseModel):
    project_info: ProjectInfo
    environment: EnvironmentCheckResult
    repository_context: list[RetrievedRepositoryContext] = Field(default_factory=list)


class EnvironmentAgentOutput(BaseModel):
    compatibility_summary: str = Field(min_length=1)
    missing_requirements: list[str] = Field(default_factory=list)
    remediation_steps: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class MentorAgentInput(BaseModel):
    question: str = Field(min_length=1)
    project_info: ProjectInfo
    repository_context: list[RetrievedRepositoryContext] = Field(default_factory=list)
    conversation_summary: str | None = None


class MentorAgentOutput(BaseModel):
    answer: str = Field(min_length=1)
    teaching_points: list[str] = Field(default_factory=list)
    suggested_exercises: list[str] = Field(default_factory=list)
    citations: list[RetrievedRepositoryContext] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class AgentResponse[T: BaseModel](BaseModel):
    """Envelope for structured AI output plus production metadata."""

    output: T
    metadata: AgentRunMetadata
