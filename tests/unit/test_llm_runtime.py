import pytest
from pydantic import BaseModel

from devpilot.ai.runtime import LLMRuntime


class Output(BaseModel):
    value: str


class FakeResult:
    output = Output(value="ok")

    def usage(self):
        return type(
            "Usage",
            (),
            {
                "requests": 1,
                "tool_calls": 0,
                "input_tokens": 3,
                "output_tokens": 2,
            },
        )()


class FakeAgent:
    def run_sync(self, *args, **kwargs):
        return FakeResult()


class FakeProvider:
    name = "fake"
    model_name = "fake-model"

    def create_agent(self, **kwargs):
        return FakeAgent()


@pytest.mark.asyncio
async def test_llm_runtime_uses_provider_interface() -> None:
    response = await LLMRuntime(provider=FakeProvider()).run_structured(
        agent_name="test-agent",
        output_type=Output,
        instructions="Return structured output.",
        prompt="hello",
        fallback_factory=lambda exc: Output(value=str(exc)),
    )

    assert response.output.value == "ok"
    assert response.metadata.model == "fake:fake-model"
    assert response.metadata.fallback_used is False
    assert response.metadata.usage.total_tokens == 5
