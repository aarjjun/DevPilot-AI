from pathlib import Path
from time import perf_counter

import pytest

from devpilot.agents.production_ai_agents import MentorAgent, RepositoryAIAgent, SetupAgent
from devpilot.schemas.ai import (
    AgentResponse,
    AgentRunMetadata,
    MentorAgentInput,
    MentorAgentOutput,
    RepositoryInsight,
    RepositoryInsightInput,
    SetupAgentInput,
    TokenUsage,
)
from devpilot.schemas.project_info import CicdInfo, DetectedTechnology, DockerInfo, ProjectInfo
from devpilot.schemas.repository_intelligence import RetrievedRepositoryContext
from devpilot.schemas.setup_workflow import EnvironmentCheckResult


class FakeAIRuntime:
    def __init__(self, output, *, fail: bool = False) -> None:
        self.output = output
        self.fail = fail
        self.calls: list[dict] = []

    async def run_structured(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            return AgentResponse(
                output=kwargs["fallback_factory"](RuntimeError("provider unavailable")),
                metadata=AgentRunMetadata(
                    agent_name=kwargs["agent_name"],
                    model="fake",
                    latency_ms=1,
                    usage=TokenUsage(),
                    fallback_used=True,
                ),
            )
        return AgentResponse(
            output=self.output,
            metadata=AgentRunMetadata(
                agent_name=kwargs["agent_name"],
                model="gemini-2.5-flash",
                latency_ms=12.5,
                usage=TokenUsage(requests=1, input_tokens=40, output_tokens=20, total_tokens=60),
            ),
        )


@pytest.mark.asyncio
async def test_repository_ai_agent_uses_supplied_context_and_reports_usage(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")
    runtime = FakeAIRuntime(
        RepositoryInsight(
            summary="FastAPI app",
            citations=[context()],
            confidence_score=0.8,
        )
    )

    response = await RepositoryAIAgent(runtime=runtime).analyze(
        RepositoryInsightInput(
            repository_path=tmp_path,
            project_info=project_info(tmp_path),
            contexts=[context()],
            question="What is this?",
        )
    )

    assert response.metadata.usage.total_tokens == 60
    assert response.output.confidence_score == 0.8
    assert "Repository context" in runtime.calls[0]["prompt"]
    assert runtime.calls[0]["tools"]


@pytest.mark.asyncio
async def test_setup_agent_falls_back_when_provider_fails(tmp_path: Path) -> None:
    runtime = FakeAIRuntime(None, fail=True)

    response = await SetupAgent(runtime=runtime).recommend(
        SetupAgentInput(
            project_info=project_info(tmp_path),
            environment=EnvironmentCheckResult(
                required_executables=["python"],
                missing_executables=["python"],
            ),
        )
    )

    assert response.metadata.fallback_used
    assert response.output.confidence_score == 0
    assert "unavailable" in response.output.setup_strategy


@pytest.mark.asyncio
async def test_mentor_agent_latency_benchmark_under_fake_runtime(tmp_path: Path) -> None:
    runtime = FakeAIRuntime(
        MentorAgentOutput(answer="Read app.py first.", citations=[context()], confidence_score=0.9)
    )
    start = perf_counter()

    response = await MentorAgent(runtime=runtime).answer(
        MentorAgentInput(
            question="Where should I start?",
            project_info=project_info(tmp_path),
            repository_context=[context()],
        )
    )
    latency_ms = (perf_counter() - start) * 1000

    assert latency_ms < 100
    assert response.metadata.latency_ms == 12.5
    assert response.output.answer == "Read app.py first."


def project_info(root: Path) -> ProjectInfo:
    return ProjectInfo(
        root_path=root,
        languages=[DetectedTechnology(name="Python")],
        frameworks=[],
        package_managers=[],
        docker=DockerInfo(supported=False),
        cicd=CicdInfo(),
        build_systems=[],
        manifest_files=[Path("pyproject.toml")],
    )


def context() -> RetrievedRepositoryContext:
    return RetrievedRepositoryContext(
        chunk_id="chunk-1",
        path=Path("app.py"),
        content="print('hello')",
        start_line=1,
        end_line=1,
    )
