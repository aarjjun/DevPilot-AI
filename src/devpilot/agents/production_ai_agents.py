from typing import Any, Protocol

from pydantic import BaseModel

from devpilot.ai.context import RepositoryContextManager
from devpilot.ai.prompts import (
    DEBUGGER_AGENT_PROMPT,
    ENVIRONMENT_AGENT_PROMPT,
    GROUNDING_RULES,
    MENTOR_AGENT_PROMPT,
    REPOSITORY_AGENT_PROMPT,
    SETUP_AGENT_PROMPT,
)
from devpilot.ai.runtime import PydanticAIGeminiRuntime
from devpilot.schemas.ai import (
    AgentResponse,
    EnvironmentAgentInput,
    EnvironmentAgentOutput,
    MentorAgentInput,
    MentorAgentOutput,
    RepositoryInsight,
    RepositoryInsightInput,
    SetupAgentInput,
    SetupAgentOutput,
)
from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput
from devpilot.tools.file_system_tool import FileSystemTool


class AIRuntime(Protocol):
    async def run_structured(
        self,
        *,
        agent_name: str,
        output_type: type[BaseModel],
        instructions: str,
        prompt: str,
        fallback_factory,
        tools: list | None = None,
        message_history: list[Any] | None = None,
        conversation_id: str | None = None,
    ): ...


class RepositoryAIAgent:
    """PydanticAI RepositoryAgent that reasons only from supplied repository context."""

    def __init__(
        self,
        *,
        runtime: AIRuntime | None = None,
        context_manager: RepositoryContextManager | None = None,
    ) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()
        self._context_manager = context_manager or RepositoryContextManager()

    async def analyze(
        self,
        agent_input: RepositoryInsightInput,
        *,
        conversation_id: str | None = None,
    ) -> AgentResponse[RepositoryInsight]:
        contexts = self._context_manager.select(agent_input.contexts)
        prompt = REPOSITORY_AGENT_PROMPT.format(
            grounding_rules=GROUNDING_RULES,
            project_info=agent_input.project_info.model_dump_json(indent=2),
            question=agent_input.question or "Summarize the repository.",
            repository_context=self._context_manager.render(contexts),
        )

        def list_repository_entries() -> list[str]:
            return _top_level_entries(agent_input.repository_path)

        return await self._runtime.run_structured(
            agent_name="RepositoryAgent",
            output_type=RepositoryInsight,
            instructions=GROUNDING_RULES,
            prompt=prompt,
            fallback_factory=lambda exc: RepositoryInsight(
                summary=f"Repository insight unavailable: {exc}",
                citations=contexts,
                confidence_score=0,
            ),
            tools=[list_repository_entries],
            conversation_id=conversation_id,
        )


class SetupAgent:
    """PydanticAI setup advisor that never executes commands directly."""

    def __init__(
        self,
        *,
        runtime: AIRuntime | None = None,
        context_manager: RepositoryContextManager | None = None,
    ) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()
        self._context_manager = context_manager or RepositoryContextManager()

    async def recommend(self, agent_input: SetupAgentInput) -> AgentResponse[SetupAgentOutput]:
        contexts = self._context_manager.select(agent_input.repository_context)
        prompt = SETUP_AGENT_PROMPT.format(
            grounding_rules=GROUNDING_RULES,
            project_info=agent_input.project_info.model_dump_json(indent=2),
            environment=agent_input.environment.model_dump_json(indent=2)
            if agent_input.environment
            else "No environment report supplied.",
            learned_patterns="\n".join(agent_input.learned_patterns) or "No learned patterns.",
            repository_context=self._context_manager.render(contexts),
        )

        def list_repository_entries() -> list[str]:
            return _top_level_entries(agent_input.project_info.root_path)

        return await self._runtime.run_structured(
            agent_name="SetupAgent",
            output_type=SetupAgentOutput,
            instructions=GROUNDING_RULES,
            prompt=prompt,
            fallback_factory=lambda exc: SetupAgentOutput(
                setup_strategy=f"Setup recommendation unavailable: {exc}",
                confidence_score=0,
            ),
            tools=[list_repository_entries],
        )


class EnvironmentAIAgent:
    """PydanticAI environment advisor grounded in EnvironmentTool output."""

    def __init__(
        self,
        *,
        runtime: AIRuntime | None = None,
        context_manager: RepositoryContextManager | None = None,
    ) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()
        self._context_manager = context_manager or RepositoryContextManager()

    async def evaluate(
        self,
        agent_input: EnvironmentAgentInput,
    ) -> AgentResponse[EnvironmentAgentOutput]:
        contexts = self._context_manager.select(agent_input.repository_context)
        prompt = ENVIRONMENT_AGENT_PROMPT.format(
            grounding_rules=GROUNDING_RULES,
            project_info=agent_input.project_info.model_dump_json(indent=2),
            environment=agent_input.environment.model_dump_json(indent=2),
            repository_context=self._context_manager.render(contexts),
        )

        def supplied_environment_report() -> dict:
            return agent_input.environment.model_dump(mode="json")

        return await self._runtime.run_structured(
            agent_name="EnvironmentAgent",
            output_type=EnvironmentAgentOutput,
            instructions=GROUNDING_RULES,
            prompt=prompt,
            fallback_factory=lambda exc: EnvironmentAgentOutput(
                compatibility_summary=f"Environment evaluation unavailable: {exc}",
                missing_requirements=agent_input.environment.missing_executables,
                confidence_score=0,
            ),
            tools=[supplied_environment_report],
        )


class MentorAgent:
    """Grounded mentor for repository learning conversations."""

    def __init__(
        self,
        *,
        runtime: AIRuntime | None = None,
        context_manager: RepositoryContextManager | None = None,
    ) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()
        self._context_manager = context_manager or RepositoryContextManager()

    async def answer(self, agent_input: MentorAgentInput) -> AgentResponse[MentorAgentOutput]:
        contexts = self._context_manager.select(agent_input.repository_context)
        prompt = MENTOR_AGENT_PROMPT.format(
            grounding_rules=GROUNDING_RULES,
            conversation_summary=agent_input.conversation_summary or "No prior conversation.",
            project_info=agent_input.project_info.model_dump_json(indent=2),
            question=agent_input.question,
            repository_context=self._context_manager.render(contexts),
        )

        def supplied_context_sources() -> list[str]:
            return [context.path.as_posix() for context in contexts]

        return await self._runtime.run_structured(
            agent_name="MentorAgent",
            output_type=MentorAgentOutput,
            instructions=GROUNDING_RULES,
            prompt=prompt,
            fallback_factory=lambda exc: MentorAgentOutput(
                answer=f"Mentor answer unavailable from supplied context: {exc}",
                citations=contexts,
                confidence_score=0,
            ),
            tools=[supplied_context_sources],
        )


class ProductionDebuggerAgent:
    """PydanticAI debugger with metadata-preserving output."""

    def __init__(self, *, runtime: AIRuntime | None = None) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()

    async def diagnose_with_metadata(
        self,
        debugger_input: DebuggerInput,
    ) -> AgentResponse[DebuggerDiagnosis]:
        prompt = DEBUGGER_AGENT_PROMPT.format(
            grounding_rules=GROUNDING_RULES,
            project_summary=debugger_input.project_summary,
            environment_information=debugger_input.environment_information,
            error_logs=debugger_input.error_logs,
        )

        def supplied_debug_context() -> dict:
            return debugger_input.model_dump(mode="json")

        return await self._runtime.run_structured(
            agent_name="DebuggerAgent",
            output_type=DebuggerDiagnosis,
            instructions=GROUNDING_RULES,
            prompt=prompt,
            fallback_factory=lambda exc: DebuggerDiagnosis(
                root_cause="Root cause cannot be determined from the provided context.",
                explanation=f"Debugger fallback was used: {exc}",
                suggested_fix="Collect more logs, project facts, and environment details.",
                confidence_score=0,
            ),
            tools=[supplied_debug_context],
        )


def _top_level_entries(repository_path) -> list[str]:
    try:
        tool = FileSystemTool(workspace_root=repository_path)
        return [entry.relative_path.as_posix() for entry in tool.list_directory(".").entries]
    except Exception:
        return []
