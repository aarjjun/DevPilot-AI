from pydantic import BaseModel, Field


class DebuggerInput(BaseModel):
    """Input context for AI-assisted setup failure diagnosis."""

    error_logs: str = Field(min_length=1)
    project_summary: str = Field(min_length=1)
    environment_information: str = Field(min_length=1)


class DebuggerDiagnosis(BaseModel):
    """Structured diagnosis returned by DebuggerAgent."""

    root_cause: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    suggested_fix: str = Field(min_length=1)
    confidence_score: float = Field(ge=0, le=1)

