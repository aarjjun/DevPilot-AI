import pytest
from pydantic import BaseModel

from devpilot.ai.runtime import LLMRuntime, PydanticAIProvider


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
    async def run(self, *args, **kwargs):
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


def test_pydantic_ai_provider_creates_supported_provider_models() -> None:
    cases = [
        ("gemini", "gemini-2.5-flash", "GoogleModel"),
        ("openai", "gpt-4.1-mini", "OpenAIChatModel"),
        ("openrouter", "openai/gpt-4.1-mini", "OpenAIChatModel"),
    ]

    for provider, model, expected_type in cases:
        created = PydanticAIProvider(
            name=provider,
            model_name=model,
            api_key="test-key",
        )._model()

        assert type(created).__name__ == expected_type
