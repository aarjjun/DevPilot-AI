from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from devpilot.db.base import Base, JsonDict, TimestampMixin, UuidPrimaryKeyMixin


class Repository(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "repositories"

    url: Mapped[str] = mapped_column(String(2048), nullable=False, unique=True)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    default_branch: Mapped[str | None] = mapped_column(String(255))
    local_path: Mapped[str | None] = mapped_column(String(2048))
    last_commit_sha: Mapped[str | None] = mapped_column(String(64))
    repository_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    analyses: Mapped[list["RepositoryAnalysis"]] = relationship(back_populates="repository")
    clone_events: Mapped[list["RepositoryCloneEvent"]] = relationship(back_populates="repository")
    setup_runs: Mapped[list["SetupRun"]] = relationship(back_populates="repository")
    embedding_indexes: Mapped[list["EmbeddingIndex"]] = relationship(back_populates="repository")
    learned_patterns: Mapped[list["LearnedSetupPattern"]] = relationship(
        back_populates="repository"
    )
    learning_feedback: Mapped[list["LearnedSuggestionFeedback"]] = relationship(
        back_populates="repository"
    )
    previous_fixes: Mapped[list["PreviousFix"]] = relationship(back_populates="repository")
    ai_conversations: Mapped[list["AIConversation"]] = relationship(back_populates="repository")

    __table_args__ = (
        Index("ix_repositories_owner_name", "owner", "name"),
        Index("ix_repositories_host_owner_name", "host", "owner", "name"),
    )


class RepositoryAnalysis(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "repository_analyses"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    repository_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    project_info: Mapped[JsonDict] = mapped_column(JSON, nullable=False)

    repository: Mapped[Repository | None] = relationship(back_populates="analyses")

    __table_args__ = (Index("ix_repository_analyses_repository_path", "repository_path"),)


class RepositoryCloneEvent(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "repository_clone_events"

    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    branch: Mapped[str | None] = mapped_column(String(255))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    destination_path: Mapped[str | None] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    repository: Mapped[Repository] = relationship(back_populates="clone_events")

    __table_args__ = (
        CheckConstraint(
            "status in ('succeeded', 'failed')",
            name="repository_clone_events_status",
        ),
        Index("ix_repository_clone_events_repository_created", "repository_id", "created_at"),
    )


class WorkflowExecution(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "workflow_executions"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    request_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)
    result_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    setup_run: Mapped["SetupRun | None"] = relationship(back_populates="workflow_execution")
    steps: Mapped[list["WorkflowStepExecution"]] = relationship(back_populates="workflow_execution")
    agent_executions: Mapped[list["AgentExecution"]] = relationship(
        back_populates="workflow_execution"
    )
    logs: Mapped[list["LogEntry"]] = relationship(back_populates="workflow_execution")
    command_history: Mapped[list["CommandHistory"]] = relationship(
        back_populates="workflow_execution"
    )
    errors: Mapped[list["ErrorHistory"]] = relationship(back_populates="workflow_execution")

    __table_args__ = (
        CheckConstraint(
            "status in ('succeeded', 'failed', 'running', 'cancelled')",
            name="workflow_executions_status",
        ),
        Index("ix_workflow_executions_repository_created", "repository_id", "created_at"),
        Index("ix_workflow_executions_status_created", "status", "created_at"),
    )


class SetupRun(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "setup_runs"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_execution_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    repository_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    branch: Mapped[str | None] = mapped_column(String(255))
    workspace_root: Mapped[str | None] = mapped_column(String(2048))
    repository_path: Mapped[str | None] = mapped_column(String(2048))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    project_info: Mapped[JsonDict | None] = mapped_column(JSON)
    environment: Mapped[JsonDict | None] = mapped_column(JSON)
    install_plan: Mapped[JsonDict | None] = mapped_column(JSON)
    run_plan: Mapped[JsonDict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)

    repository: Mapped[Repository | None] = relationship(back_populates="setup_runs")
    workflow_execution: Mapped[WorkflowExecution] = relationship(back_populates="setup_run")
    logs: Mapped[list["LogEntry"]] = relationship(back_populates="setup_run")

    __table_args__ = (
        CheckConstraint("status in ('succeeded', 'failed')", name="setup_runs_status"),
        Index("ix_setup_runs_status_created", "status", "created_at"),
        Index("ix_setup_runs_repository_created", "repository_id", "created_at"),
        Index("ix_setup_runs_commit_sha", "commit_sha"),
    )


class WorkflowStepExecution(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "workflow_step_executions"

    workflow_execution_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    command_payload: Mapped[JsonDict | None] = mapped_column(JSON)
    execution_payload: Mapped[JsonDict | None] = mapped_column(JSON)

    workflow_execution: Mapped[WorkflowExecution] = relationship(back_populates="steps")

    __table_args__ = (
        UniqueConstraint("workflow_execution_id", "step_order"),
        Index("ix_workflow_steps_workflow_name", "workflow_execution_id", "name"),
    )


class AgentExecution(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "agent_executions"

    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE")
    )
    agent_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    input_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)
    output_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)

    workflow_execution: Mapped[WorkflowExecution | None] = relationship(
        back_populates="agent_executions"
    )
    ai_interactions: Mapped[list["AIInteraction"]] = relationship(back_populates="agent_execution")
    ai_decisions: Mapped[list["AIDecision"]] = relationship(back_populates="agent_execution")
    errors: Mapped[list["ErrorHistory"]] = relationship(back_populates="agent_execution")

    __table_args__ = (
        Index("ix_agent_executions_agent_created", "agent_name", "created_at"),
        Index("ix_agent_executions_workflow_agent", "workflow_execution_id", "agent_name"),
    )


class LogEntry(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "log_entries"

    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE")
    )
    setup_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("setup_runs.id", ondelete="CASCADE")
    )
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    stream: Mapped[str] = mapped_column(String(32), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    workflow_execution: Mapped[WorkflowExecution | None] = relationship(back_populates="logs")
    setup_run: Mapped[SetupRun | None] = relationship(back_populates="logs")

    __table_args__ = (
        Index("ix_log_entries_workflow_sequence", "workflow_execution_id", "sequence"),
        Index("ix_log_entries_setup_run_sequence", "setup_run_id", "sequence"),
    )


class CommandHistory(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "command_history"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE")
    )
    agent_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="SET NULL")
    )
    command_type: Mapped[str] = mapped_column(String(64), nullable=False)
    executable: Mapped[str] = mapped_column(String(255), nullable=False)
    args: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    cwd: Mapped[str | None] = mapped_column(String(2048))
    exit_code: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    timed_out: Mapped[bool] = mapped_column(default=False, nullable=False)
    succeeded: Mapped[bool] = mapped_column(default=False, nullable=False)
    stdout_log_id: Mapped[str | None] = mapped_column(
        ForeignKey("log_entries.id", ondelete="SET NULL")
    )
    stderr_log_id: Mapped[str | None] = mapped_column(
        ForeignKey("log_entries.id", ondelete="SET NULL")
    )
    command_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    workflow_execution: Mapped[WorkflowExecution | None] = relationship(
        back_populates="command_history"
    )

    __table_args__ = (
        Index("ix_command_history_repository_created", "repository_id", "created_at"),
        Index("ix_command_history_workflow_created", "workflow_execution_id", "created_at"),
        Index("ix_command_history_executable_created", "executable", "created_at"),
    )


class ErrorHistory(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "error_history"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="SET NULL")
    )
    agent_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="SET NULL")
    )
    setup_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("setup_runs.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    stack_trace: Mapped[str | None] = mapped_column(Text)
    resolved: Mapped[bool] = mapped_column(default=False, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    workflow_execution: Mapped[WorkflowExecution | None] = relationship(back_populates="errors")
    agent_execution: Mapped[AgentExecution | None] = relationship(back_populates="errors")

    __table_args__ = (
        CheckConstraint(
            "severity in ('info', 'warning', 'error', 'critical')",
            name="error_history_severity",
        ),
        Index("ix_error_history_repository_created", "repository_id", "created_at"),
        Index("ix_error_history_resolved_created", "resolved", "created_at"),
    )


class AIInteraction(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "ai_interactions"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="SET NULL")
    )
    agent_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="SET NULL")
    )
    interaction_type: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str] = mapped_column(String(255), nullable=False)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    response_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float)

    agent_execution: Mapped[AgentExecution | None] = relationship(back_populates="ai_interactions")

    __table_args__ = (
        Index("ix_ai_interactions_type_created", "interaction_type", "created_at"),
        Index("ix_ai_interactions_repository_created", "repository_id", "created_at"),
    )


class AIConversation(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "ai_conversations"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    title: Mapped[str | None] = mapped_column(String(512))
    conversation_type: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    conversation_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    repository: Mapped[Repository | None] = relationship(back_populates="ai_conversations")
    messages: Mapped[list["AIConversationMessage"]] = relationship(back_populates="conversation")

    __table_args__ = (
        Index("ix_ai_conversations_repository_created", "repository_id", "created_at"),
        Index("ix_ai_conversations_type_created", "conversation_type", "created_at"),
    )


class AIConversationMessage(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "ai_conversation_messages"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer)
    message_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    conversation: Mapped[AIConversation] = relationship(back_populates="messages")

    __table_args__ = (
        CheckConstraint(
            "role in ('system', 'user', 'assistant', 'tool')",
            name="ai_conversation_messages_role",
        ),
        Index("ix_ai_conversation_messages_conversation_created", "conversation_id", "created_at"),
    )


class AIDecision(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "ai_decisions"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    workflow_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="SET NULL")
    )
    agent_execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="SET NULL")
    )
    decision_type: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)
    confidence_score: Mapped[float | None] = mapped_column(Float)
    source_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    agent_execution: Mapped[AgentExecution | None] = relationship(back_populates="ai_decisions")

    __table_args__ = (
        Index("ix_ai_decisions_repository_created", "repository_id", "created_at"),
        Index("ix_ai_decisions_type_created", "decision_type", "created_at"),
    )


class EmbeddingIndex(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "embedding_indexes"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    repository_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    collection_name: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    parsed_file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped_file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False)

    repository: Mapped[Repository | None] = relationship(back_populates="embedding_indexes")
    chunks: Mapped[list["EmbeddingChunkMetadata"]] = relationship(back_populates="embedding_index")

    __table_args__ = (
        Index("ix_embedding_indexes_repository_path", "repository_path"),
        Index("ix_embedding_indexes_repository_created", "repository_id", "created_at"),
    )


class EmbeddingChunkMetadata(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "embedding_chunk_metadata"

    embedding_index_id: Mapped[str] = mapped_column(
        ForeignKey("embedding_indexes.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_id: Mapped[str] = mapped_column(String(128), nullable=False)
    path: Mapped[str] = mapped_column(String(2048), nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    embedding_index: Mapped[EmbeddingIndex] = relationship(back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("embedding_index_id", "chunk_id"),
        Index("ix_embedding_chunks_path", "path"),
    )


class UserPreference(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "user_preferences"

    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "key"),
        Index("ix_user_preferences_user", "user_id"),
    )


class PreviousFix(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "previous_fixes"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    error_history_id: Mapped[str | None] = mapped_column(
        ForeignKey("error_history.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    solution: Mapped[str] = mapped_column(Text, nullable=False)
    files_changed: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    commands_run: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    verification_payload: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    repository: Mapped[Repository | None] = relationship(back_populates="previous_fixes")

    __table_args__ = (
        Index("ix_previous_fixes_repository_created", "repository_id", "created_at"),
        Index("ix_previous_fixes_verified_created", "verified", "created_at"),
    )


class LearnedSetupPattern(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "learned_setup_patterns"

    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    pattern_type: Mapped[str] = mapped_column(String(255), nullable=False)
    language: Mapped[str | None] = mapped_column(String(255))
    framework: Mapped[str | None] = mapped_column(String(255))
    package_manager: Mapped[str | None] = mapped_column(String(255))
    trigger_fingerprint: Mapped[str] = mapped_column(String(512), nullable=False)
    setup_commands: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    run_commands: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pattern_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    repository: Mapped[Repository | None] = relationship(back_populates="learned_patterns")
    feedback: Mapped[list["LearnedSuggestionFeedback"]] = relationship(back_populates="pattern")

    __table_args__ = (
        UniqueConstraint("pattern_type", "trigger_fingerprint"),
        Index("ix_learned_patterns_framework_package", "framework", "package_manager"),
        Index("ix_learned_patterns_confidence", "confidence_score"),
    )


class LearnedSuggestionFeedback(Base, TimestampMixin, UuidPrimaryKeyMixin):
    __tablename__ = "learned_suggestion_feedback"

    learned_pattern_id: Mapped[str] = mapped_column(
        ForeignKey("learned_setup_patterns.id", ondelete="CASCADE"),
        nullable=False,
    )
    repository_id: Mapped[str | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL")
    )
    repository_path: Mapped[str | None] = mapped_column(String(2048))
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_before: Mapped[float] = mapped_column(Float, nullable=False)
    confidence_after: Mapped[float] = mapped_column(Float, nullable=False)
    feedback_metadata: Mapped[JsonDict] = mapped_column(JSON, default=dict, nullable=False)

    pattern: Mapped[LearnedSetupPattern] = relationship(back_populates="feedback")
    repository: Mapped[Repository | None] = relationship(back_populates="learning_feedback")

    __table_args__ = (
        CheckConstraint(
            "decision in ('approved', 'rejected')",
            name="learned_suggestion_feedback_decision",
        ),
        Index("ix_learning_feedback_pattern_created", "learned_pattern_id", "created_at"),
        Index("ix_learning_feedback_decision_created", "decision", "created_at"),
    )
