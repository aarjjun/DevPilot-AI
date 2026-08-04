from pathlib import Path

import pytest

from devpilot.schemas.repository_intelligence import (
    EmbeddedRepositoryChunk,
    RepositoryAnswer,
    RepositoryQuestionInput,
    RepositorySearchRequest,
    RetrievalBenchmarkCase,
    RetrievedRepositoryContext,
)
from devpilot.services.repository_intelligence_service import RepositoryIntelligenceService


class FakeEmbeddingProvider:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [[float(len(text)), 1.0] for text in texts]


class FailingEmbeddingProvider:
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding provider unavailable")


class FakeVectorStore:
    def __init__(self) -> None:
        self.collections: dict[str, list[EmbeddedRepositoryChunk]] = {}
        self.queries: list[tuple[str, list[float], int]] = []

    def upsert_chunks(
        self,
        *,
        collection_name: str,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None:
        self.collections.setdefault(collection_name, []).extend(chunks)

    def replace_repository_chunks(
        self,
        *,
        collection_name: str,
        repository_path: Path,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None:
        self.collections[collection_name] = chunks

    def query(
        self,
        *,
        collection_name: str,
        query_embedding: list[float],
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[RetrievedRepositoryContext]:
        self.queries.append((collection_name, query_embedding, top_k))
        chunks = [
            chunk
            for chunk in self.collections.get(collection_name, [])
            if not filters
            or all(
                getattr(chunk.chunk, key) == value
                or chunk.chunk.metadata.get(key) == value
                or (isinstance(value, list) and getattr(chunk.chunk, key) in value)
                for key, value in filters.items()
            )
        ][:top_k]
        return [
            RetrievedRepositoryContext(
                chunk_id=chunk.chunk.id,
                path=chunk.chunk.path,
                content=chunk.chunk.content,
                start_line=chunk.chunk.start_line,
                end_line=chunk.chunk.end_line,
                distance=0.1,
                language=chunk.chunk.language,
                chunk_type=chunk.chunk.chunk_type,
                symbol_name=chunk.chunk.symbol_name,
            )
            for chunk in chunks
        ]


class FakeQAClient:
    def __init__(self) -> None:
        self.question: str | None = None
        self.contexts: list[RetrievedRepositoryContext] = []

    async def answer(
        self,
        *,
        question: str,
        contexts: list[RetrievedRepositoryContext],
    ) -> RepositoryAnswer:
        self.question = question
        self.contexts = contexts
        return RepositoryAnswer(
            answer=f"Grounded answer using {contexts[0].path.as_posix()}",
            citations=contexts,
            confidence_score=0.8,
        )


def test_parse_repository_skips_binary_node_modules_and_build_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text("ignored", encoding="utf-8")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "bundle.js").write_text("ignored", encoding="utf-8")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "binary.dat").write_bytes(b"abc\x00def")

    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    files, skipped_count = service.parse_repository(tmp_path)

    assert [file.relative_path for file in files] == [Path("src/app.py")]
    assert skipped_count == 2


def test_index_repository_does_not_embed_empty_chunks(tmp_path: Path) -> None:
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    (tmp_path / "README.md").write_text("hello", encoding="utf-8")
    embedding_provider = FakeEmbeddingProvider()
    service = RepositoryIntelligenceService(
        embedding_provider=embedding_provider,
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    result = service.index_repository(tmp_path, collection_name="repo_empty")

    assert result.chunk_count == 1
    assert embedding_provider.texts == ["hello"]


def test_chunk_files_splits_large_text_with_line_metadata(tmp_path: Path) -> None:
    file_path = tmp_path / "README.md"
    file_path.write_text("\n".join(f"line {index}" for index in range(1, 21)), encoding="utf-8")
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
        chunk_max_chars=40,
        chunk_overlap_lines=1,
    )

    files, _ = service.parse_repository(tmp_path)
    chunks = service.chunk_files(files)

    assert len(chunks) > 1
    assert chunks[0].path == Path("README.md")
    assert chunks[0].start_line == 1
    assert chunks[1].start_line <= chunks[0].end_line


def test_chunk_files_uses_tree_sitter_for_python_symbols(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "class Service:\n"
        "    def run(self):\n"
        "        return 'ok'\n\n"
        "def main():\n"
        "    return Service().run()\n",
        encoding="utf-8",
    )
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    files, _ = service.parse_repository(tmp_path)
    chunks = service.chunk_files(files)

    assert {chunk.symbol_name for chunk in chunks} >= {"Service", "main"}
    assert {chunk.language for chunk in chunks} == {"python"}


def test_index_repository_embeds_and_stores_chunks(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("def main():\n    return 'ok'", encoding="utf-8")
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()
    service = RepositoryIntelligenceService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
        qa_client=FakeQAClient(),
    )

    result = service.index_repository(tmp_path, collection_name="repo_test")

    assert result.collection_name == "repo_test"
    assert result.parsed_file_count == 1
    assert result.chunk_count == 1
    assert len(embedding_provider.texts) == 1
    assert len(vector_store.collections["repo_test"]) == 1


def test_index_repository_skips_embedding_when_fingerprint_is_unchanged(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("def main():\n    return 'ok'", encoding="utf-8")
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()
    service = RepositoryIntelligenceService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
        qa_client=FakeQAClient(),
    )

    first = service.index_repository(tmp_path, collection_name="repo_changed")
    second = service.index_repository(tmp_path, collection_name="repo_changed")

    assert first.updated is True
    assert second.updated is False
    assert len(embedding_provider.texts) == first.chunk_count


@pytest.mark.asyncio
async def test_answer_question_retrieves_context_and_uses_qa_client(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("The main app starts in app/main.py.", encoding="utf-8")
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()
    qa_client = FakeQAClient()
    service = RepositoryIntelligenceService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
        qa_client=qa_client,
    )
    service.index_repository(tmp_path)

    answer = await service.answer_question(
        RepositoryQuestionInput(repository_path=tmp_path, question="Where does the main app start?")
    )

    assert answer.answer == "Grounded answer using README.md"
    assert answer.citations[0].path == Path("README.md")
    assert qa_client.question == "Where does the main app start?"


@pytest.mark.asyncio
async def test_answer_question_uses_safe_lexical_context_before_embeddings(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text("The main app starts in app/main.py.", encoding="utf-8")
    qa_client = FakeQAClient()
    service = RepositoryIntelligenceService(
        embedding_provider=FailingEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=qa_client,
    )

    answer = await service.answer_question(
        RepositoryQuestionInput(repository_path=tmp_path, question="Where does the main app start?")
    )

    assert answer.answer == "Grounded answer using README.md"
    assert qa_client.contexts[0].path == Path("README.md")


@pytest.mark.asyncio
async def test_answer_question_falls_back_to_overview_context_without_embeddings(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text(
        "LinkedInSpeak helps generate LinkedIn posts.",
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"react":"latest","vite":"latest"}}',
        encoding="utf-8",
    )
    qa_client = FakeQAClient()
    service = RepositoryIntelligenceService(
        embedding_provider=FailingEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=qa_client,
    )

    answer = await service.answer_question(
        RepositoryQuestionInput(
            repository_path=tmp_path,
            question="What is this repo about and which framework is used?",
        )
    )

    assert "Detected tech stack" in answer.answer
    assert "React" in answer.answer
    assert answer.citations[0].path == Path("README.md")
    assert qa_client.question is None


@pytest.mark.asyncio
async def test_answer_question_uses_deterministic_summary_for_stack_questions(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text(
        "# LinkedInSpeak\nGenerate stronger LinkedIn posts from short ideas.",
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"@vitejs/plugin-react":"latest","react":"latest","vite":"latest"},'
        '"devDependencies":{"typescript":"latest"}}',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.jsx").write_text("import React from 'react';", encoding="utf-8")
    qa_client = FakeQAClient()
    service = RepositoryIntelligenceService(
        embedding_provider=FailingEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=qa_client,
    )

    answer = await service.answer_question(
        RepositoryQuestionInput(
            repository_path=tmp_path,
            question="what is this repo about and what techstack it used",
        )
    )

    assert "Detected tech stack" in answer.answer
    assert "React" in answer.answer
    assert "JavaScript" in answer.answer or "TypeScript" in answer.answer
    assert answer.citations[0].path == Path("README.md")
    assert qa_client.question is None


@pytest.mark.asyncio
async def test_answer_question_detects_environment_requirements(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env.example").write_text("DATABASE_URL=\nJWT_SECRET=\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text(
        "const secret = process.env.JWT_SECRET;\n"
        "const database = process.env['DATABASE_URL'];\n",
        encoding="utf-8",
    )
    qa_client = FakeQAClient()
    service = RepositoryIntelligenceService(
        embedding_provider=FailingEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=qa_client,
    )

    answer = await service.answer_question(
        RepositoryQuestionInput(
            repository_path=tmp_path,
            question="is .env required for this project",
        )
    )

    assert "Yes" in answer.answer
    assert ".env.example" in answer.answer
    assert "DATABASE_URL" in answer.answer
    assert "JWT_SECRET" in answer.answer
    assert {context.path for context in answer.citations} >= {
        Path(".env.example"),
        Path("src/auth.ts"),
    }
    assert qa_client.question is None


def test_hybrid_search_combines_vector_and_lexical_results(tmp_path: Path) -> None:
    (tmp_path / "api.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/health')\n"
        "def health():\n"
        "    return {}\n",
        encoding="utf-8",
    )
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    result = service.hybrid_search(
        RepositorySearchRequest(
            repository_path=tmp_path,
            query="health endpoint",
            filters={"language": "python"},
        )
    )

    assert result.contexts
    assert result.lexical_matches >= 1
    assert result.vector_matches >= 1
    assert result.contexts[0].language == "python"


def test_dependency_analysis_reads_package_manifests(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"next":"15.0.0"},"devDependencies":{"typescript":"5.0.0"}}',
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.116.0"]\n',
        encoding="utf-8",
    )
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    result = service.analyze_dependencies(tmp_path)

    assert result.package_managers == ["npm", "pip"]
    assert {dependency.name for dependency in result.dependencies} >= {"next", "fastapi"}
    assert result.dev_dependencies[0].name == "typescript"


def test_api_flow_explanation_uses_grounded_citations(tmp_path: Path) -> None:
    (tmp_path / "routes.py").write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n"
        "@router.get('/users')\n"
        "def users():\n"
        "    return []\n",
        encoding="utf-8",
    )
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    result = service.explain_api_flow(tmp_path)

    assert result.flow_type == "api"
    assert result.citations
    assert result.confidence_score > 0.5


def test_retrieval_benchmark_reports_recall_and_latency(tmp_path: Path) -> None:
    (tmp_path / "auth.py").write_text("def login():\n    return 'token'\n", encoding="utf-8")
    service = RepositoryIntelligenceService(
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=FakeVectorStore(),
        qa_client=FakeQAClient(),
    )

    result = service.benchmark_retrieval(
        tmp_path,
        [RetrievalBenchmarkCase(query="login token", expected_paths=["auth.py"])],
    )

    assert result.case_count == 1
    assert result.average_recall_at_k == 1.0
    assert result.average_latency_ms >= 0
