from typing import Protocol

from devpilot.agents.production_ai_agents import ProductionDebuggerAgent
from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput


class DebuggerLLMClient(Protocol):
    """Provider boundary used by DebuggerAgent."""

    async def diagnose(self, prompt: str) -> DebuggerDiagnosis: ...


class DebuggerAgent:
    """Diagnose setup failures using only provided context."""

    def __init__(self, llm_client: DebuggerLLMClient | None = None) -> None:
        self._llm_client = llm_client
        self._production_agent = ProductionDebuggerAgent()

    async def diagnose(self, debugger_input: DebuggerInput) -> DebuggerDiagnosis:
        if self._llm_client is None:
            return (await self._production_agent.diagnose_with_metadata(debugger_input)).output
        prompt = self._build_prompt(debugger_input)
        return await self._llm_client.diagnose(prompt)

    async def diagnose_with_metadata(self, debugger_input: DebuggerInput):
        if self._llm_client is None:
            return await self._production_agent.diagnose_with_metadata(debugger_input)
        diagnosis = await self.diagnose(debugger_input)
        from devpilot.schemas.ai import AgentResponse, AgentRunMetadata

        return AgentResponse(
            output=diagnosis,
            metadata=AgentRunMetadata(
                agent_name="DebuggerAgent",
                model="test-double",
                latency_ms=0,
            ),
        )

    @staticmethod
    def _build_prompt(debugger_input: DebuggerInput) -> str:
        return f"""
You are diagnosing a developer setup failure.

Rules:
- Base the diagnosis only on the context below.
- Do not invent files, commands, dependencies, environment variables, versions, or services.
- If the root cause is not supported by the context, say that the root cause cannot be
  determined from the provided context.
- Keep confidence low when evidence is incomplete or ambiguous.
- Suggested fixes must be actionable and must not assume tools or files that are not present
  in the provided context.

Required output fields:
- root_cause
- explanation
- suggested_fix
- confidence_score between 0 and 1

Project summary:
{debugger_input.project_summary}

Environment information:
{debugger_input.environment_information}

Error logs:
{debugger_input.error_logs}
""".strip()


DEBUGGER_SYSTEM_INSTRUCTIONS = """
You are DevPilot AI's DebuggerAgent.
Your only job is to explain setup failures using the supplied project summary,
environment information, and error logs.

Never use outside knowledge as evidence for this specific diagnosis.
Never claim a root cause unless it is directly supported by the supplied context.
When evidence is weak, state that clearly and lower the confidence score.
""".strip()
