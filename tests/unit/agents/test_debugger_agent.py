import pytest

from devpilot.agents.debugger_agent import DebuggerAgent
from devpilot.schemas.debugger import DebuggerDiagnosis, DebuggerInput


class FakeDebuggerLLMClient:
    def __init__(self) -> None:
        self.prompt: str | None = None

    async def diagnose(self, prompt: str) -> DebuggerDiagnosis:
        self.prompt = prompt
        return DebuggerDiagnosis(
            root_cause="Node.js is missing.",
            explanation="The logs include 'node is not recognized'.",
            suggested_fix="Install Node.js and retry the setup command.",
            confidence_score=0.92,
        )


@pytest.mark.asyncio
async def test_debugger_agent_returns_structured_diagnosis() -> None:
    client = FakeDebuggerLLMClient()
    agent = DebuggerAgent(llm_client=client)

    result = await agent.diagnose(
        DebuggerInput(
            error_logs="'node' is not recognized as an internal or external command",
            project_summary="TypeScript Next.js app using pnpm.",
            environment_information="git installed, pnpm installed, node missing.",
        )
    )

    assert result.root_cause == "Node.js is missing."
    assert result.confidence_score == 0.92
    assert client.prompt is not None
    assert "Do not invent files" in client.prompt
    assert "node missing" in client.prompt


def test_debugger_diagnosis_rejects_invalid_confidence() -> None:
    with pytest.raises(ValueError):
        DebuggerDiagnosis(
            root_cause="Unknown",
            explanation="Insufficient context.",
            suggested_fix="Collect more logs.",
            confidence_score=1.5,
        )

