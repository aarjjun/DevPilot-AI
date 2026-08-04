from collections.abc import Callable
from time import perf_counter
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from devpilot.config.settings import Settings, get_settings
from devpilot.schemas.ai import AgentResponse, AgentRunMetadata, TokenUsage

OutputT = TypeVar("OutputT", bound=BaseModel)
FallbackFactory = Callable[[Exception], OutputT]


class LLMProvider(Protocol):
    """Provider-neutral structured LLM boundary."""

    name: str
    model_name: str

    def create_agent(
        self,
        *,
        output_type: type[OutputT],
        instructions: str,
        retries: int,
        tools: list[Callable[..., Any]],
    ): ...


class PydanticAIProvider:
    """PydanticAI-backed provider adapter."""

    def __init__(self, *, name: str, model_name: str, api_key: str | None = None) -> None:
        self.name = name
        self.model_name = model_name
        self._api_key = api_key

    def create_agent(
        self,
        *,
        output_type: type[OutputT],
        instructions: str,
        retries: int,
        tools: list[Callable[..., Any]],
    ):
        from pydantic_ai import Agent

        return Agent(
            self._model(),
            output_type=output_type,
            instructions=instructions,
            retries=retries,
            tools=tools,
        )

    def _model(self):
        if self.name == "gemini":
            return self._gemini_model()
        if self.name == "openai":
            return self._openai_model()
        if self.name == "openrouter":
            return self._openrouter_model()
        raise RuntimeError(f"Unsupported LLM provider: {self.name}")

    def _gemini_model(self):
        try:
            from pydantic_ai.models.google import GoogleModel
            from pydantic_ai.providers.google import GoogleProvider
        except ImportError as exc:  # pragma: no cover - dependency is declared.
            raise RuntimeError("PydanticAI Google provider is not installed.") from exc
        if self._api_key:
            return GoogleModel(self.model_name, provider=GoogleProvider(api_key=self._api_key))
        return f"google:{self.model_name}"

    def _openai_model(self):
        if self._api_key:
            try:
                from pydantic_ai.models.openai import OpenAIChatModel
                from pydantic_ai.providers.openai import OpenAIProvider
            except ImportError as exc:  # pragma: no cover - optional provider.
                raise RuntimeError("PydanticAI OpenAI provider is not installed.") from exc
            return OpenAIChatModel(self.model_name, provider=OpenAIProvider(api_key=self._api_key))
        return f"openai:{self.model_name}"

    def _openrouter_model(self):
        if not self._api_key:
            raise RuntimeError("OpenRouter requires an API key.")
        try:
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider
        except ImportError as exc:  # pragma: no cover - optional provider.
            raise RuntimeError("PydanticAI OpenAI provider is not installed.") from exc
        return OpenAIChatModel(
            self.model_name,
            provider=OpenAIProvider(
                api_key=self._api_key,
                base_url="https://openrouter.ai/api/v1",
            ),
        )


class LLMRuntime:
    """Provider-independent structured-output runtime."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        provider: LLMProvider | None = None,
        retries: int | None = None,
        total_tokens_limit: int | None = 32_000,
    ) -> None:
        self._settings = settings or get_settings()
        self._provider = provider or provider_from_settings(self._settings)
        self._retries = retries if retries is not None else self._settings.ai_retries
        self._total_tokens_limit = total_tokens_limit or self._settings.ai_total_tokens_limit

    async def run_structured(
        self,
        *,
        agent_name: str,
        output_type: type[OutputT],
        instructions: str,
        prompt: str,
        fallback_factory: FallbackFactory[OutputT],
        tools: list[Callable[..., Any]] | None = None,
        message_history: list[Any] | None = None,
        conversation_id: str | None = None,
    ) -> AgentResponse[OutputT]:
        start = perf_counter()
        try:
            agent = self._provider.create_agent(
                output_type=output_type,
                instructions=instructions,
                retries=self._retries,
                tools=tools or [],
            )
            result = await agent.run(
                prompt,
                message_history=message_history,
                conversation_id=conversation_id,
                usage_limits=self._usage_limits(),
            )
            output = _result_output(result)
            if not isinstance(output, output_type):
                raise RuntimeError(f"{agent_name} returned an invalid structured output.")
            return AgentResponse(
                output=output,
                metadata=AgentRunMetadata(
                    agent_name=agent_name,
                    model=f"{self._provider.name}:{self._provider.model_name}",
                    latency_ms=_elapsed_ms(start),
                    usage=_usage_from_result(result),
                    fallback_used=False,
                ),
            )
        except Exception as exc:
            return AgentResponse(
                output=fallback_factory(exc),
                metadata=AgentRunMetadata(
                    agent_name=agent_name,
                    model=f"{self._provider.name}:{self._provider.model_name}",
                    latency_ms=_elapsed_ms(start),
                    usage=TokenUsage(),
                    fallback_used=True,
                ),
            )

    def _usage_limits(self):
        from pydantic_ai.usage import UsageLimits

        return UsageLimits(total_tokens_limit=self._total_tokens_limit)


def provider_from_settings(settings: Settings) -> LLMProvider:
    return PydanticAIProvider(
        name=settings.llm_provider,
        model_name=settings.llm_model or settings.gemini_model,
        api_key=settings.llm_api_key,
    )


PydanticAIGeminiRuntime = LLMRuntime


def _result_output(result: Any) -> Any:
    output = getattr(result, "output", None)
    if output is None:
        output = getattr(result, "data", None)
    return output


def _usage_from_result(result: Any) -> TokenUsage:
    usage_getter = getattr(result, "usage", None)
    usage = usage_getter() if callable(usage_getter) else getattr(result, "usage", None)
    if usage is None:
        return TokenUsage()
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    return TokenUsage(
        requests=int(getattr(usage, "requests", 0) or 0),
        tool_calls=int(getattr(usage, "tool_calls", 0) or 0),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
    )


def _elapsed_ms(start: float) -> float:
    return round((perf_counter() - start) * 1000, 2)
