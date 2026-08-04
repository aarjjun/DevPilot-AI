from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class LearnedStackFacts(BaseModel):
    """Long-term setup facts learned for a repository stack."""

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    required_versions: dict[str, str] = Field(default_factory=dict)
    environment_variables: list[str] = Field(default_factory=list)
    startup_commands: list[list[str]] = Field(default_factory=list)
    common_failures: list[str] = Field(default_factory=list)
    successful_fixes: list[str] = Field(default_factory=list)
    execution_time_ms: float | None = None


class LearnedSuggestion(BaseModel):
    """Suggestion retrieved from previous similar repositories."""

    pattern_id: str
    source_repository_url: str | None = None
    stack_summary: str
    facts: LearnedStackFacts
    confidence_score: float = Field(ge=0, le=1)
    similarity_score: float = Field(ge=0, le=1)
    rationale: str
    approved_count: int = 0
    rejected_count: int = 0


class LearningSuggestionRequest(BaseModel):
    repository_path: Path
    top_k: int = Field(default=3, ge=1, le=10)


class LearningSuggestionResponse(BaseModel):
    repository_path: Path
    suggestions: list[LearnedSuggestion]


class LearningFeedbackRequest(BaseModel):
    pattern_id: str
    repository_path: Path | None = None
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=2000)


class LearningFeedbackResponse(BaseModel):
    pattern_id: str
    decision: Literal["approved", "rejected"]
    confidence_before: float
    confidence_after: float
