import hashlib
import json
import re
import time
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any, Protocol

from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.ai.context import RepositoryContextManager
from devpilot.ai.prompts import GROUNDING_RULES
from devpilot.ai.runtime import PydanticAIGeminiRuntime
from devpilot.config.settings import Settings, get_settings
from devpilot.schemas.project_info import ProjectInfo
from devpilot.schemas.repository_intelligence import (
    DependencyAnalysis,
    DependencyItem,
    EmbeddedRepositoryChunk,
    ParsedRepositoryFile,
    RepositoryAnswer,
    RepositoryArchitectureExplanation,
    RepositoryChunk,
    RepositoryFlowExplanation,
    RepositoryIndexResult,
    RepositoryQuestionInput,
    RepositorySearchFilters,
    RepositorySearchRequest,
    RepositorySearchResult,
    RetrievalBenchmarkCase,
    RetrievalBenchmarkResult,
    RetrievedRepositoryContext,
)
from devpilot.services.embedding_service import EmbeddingProvider, GeminiEmbeddingProvider
from devpilot.services.vector_store import ChromaVectorStore, VectorStore
from devpilot.tools.file_system_tool import FileSystemTool


class RepositoryQuestionAnswerClient(Protocol):
    """Provider boundary for grounded repository Q&A."""

    async def answer(
        self,
        *,
        question: str,
        contexts: list[RetrievedRepositoryContext],
    ) -> RepositoryAnswer: ...


class PydanticAIGeminiRepositoryQAClient:
    """Ground repository Q&A in retrieved context using PydanticAI and Gemini."""

    def __init__(
        self,
        *,
        runtime: PydanticAIGeminiRuntime | None = None,
        context_manager: RepositoryContextManager | None = None,
    ) -> None:
        self._runtime = runtime or PydanticAIGeminiRuntime()
        self._context_manager = context_manager or RepositoryContextManager()

    async def answer(
        self,
        *,
        question: str,
        contexts: list[RetrievedRepositoryContext],
    ) -> RepositoryAnswer:
        bounded_contexts = self._context_manager.select(contexts)
        prompt = self._build_prompt(question=question, contexts=bounded_contexts)

        def supplied_context_sources() -> list[str]:
            return [context.path.as_posix() for context in bounded_contexts]

        response = await self._runtime.run_structured(
            agent_name="RepositoryQuestionAnswerAgent",
            output_type=RepositoryAnswer,
            instructions=REPOSITORY_QA_SYSTEM_INSTRUCTIONS,
            prompt=prompt,
            fallback_factory=lambda exc: RepositoryAnswer(
                answer=f"Repository answer unavailable from supplied context: {exc}",
                citations=bounded_contexts,
                confidence_score=0,
            ),
            tools=[supplied_context_sources],
        )
        return response.output.model_copy(update={"citations": bounded_contexts})

    @staticmethod
    def _build_prompt(*, question: str, contexts: list[RetrievedRepositoryContext]) -> str:
        return f"""
Answer the repository question using only the retrieved context.

{GROUNDING_RULES}

Question:
{question}

Retrieved context:
{RepositoryContextManager.render(contexts)}
""".strip()


class RepositoryIntelligenceService:
    """Parse, chunk, embed, store, retrieve, and explain repositories."""

    IGNORED_DIRS = {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "__pycache__",
        "node_modules",
        "dist",
        "build",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
        "coverage",
        ".cache",
        "cache",
    }
    BINARY_EXTENSIONS = {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pyc",
        ".pyo",
        ".class",
        ".jar",
        ".woff",
        ".woff2",
        ".ttf",
    }
    IGNORED_FILES = {
        ".gitkeep",
        ".DS_Store",
        "Thumbs.db",
    }
    LANGUAGE_BY_EXTENSION = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "tsx",
        ".go": "go",
        ".rs": "rust",
        ".java": "java",
        ".kt": "kotlin",
        ".cs": "c_sharp",
        ".php": "php",
        ".rb": "ruby",
        ".swift": "swift",
        ".c": "c",
        ".h": "c",
        ".cpp": "cpp",
        ".hpp": "cpp",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
        ".toml": "toml",
        ".md": "markdown",
        ".html": "html",
        ".css": "css",
    }
    STRUCTURAL_NODE_TYPES = {
        "function_definition",
        "class_definition",
        "method_definition",
        "function_declaration",
        "method_declaration",
        "class_declaration",
        "interface_declaration",
        "lexical_declaration",
        "export_statement",
        "variable_declaration",
        "arrow_function",
        "call_expression",
    }
    AUTH_TERMS = {
        "auth",
        "authenticate",
        "authentication",
        "authorization",
        "login",
        "logout",
        "jwt",
        "token",
        "session",
        "password",
        "oauth",
        "permission",
    }
    API_TERMS = {
        "api",
        "router",
        "route",
        "endpoint",
        "controller",
        "handler",
        "fastapi",
        "express",
        "fetch",
        "axios",
        "http",
    }

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        vector_store: VectorStore | None = None,
        qa_client: RepositoryQuestionAnswerClient | None = None,
        settings: Settings | None = None,
        chunk_max_chars: int = 3_500,
        chunk_overlap_lines: int = 8,
    ) -> None:
        self._settings = settings or get_settings()
        self._embedding_provider = embedding_provider
        self._vector_store = vector_store
        self._qa_client = qa_client
        self._chunk_max_chars = chunk_max_chars
        self._chunk_overlap_lines = chunk_overlap_lines

    def parse_repository(
        self,
        repository_path: Path | str,
    ) -> tuple[list[ParsedRepositoryFile], int]:
        root = Path(repository_path).resolve()
        parsed_files: list[ParsedRepositoryFile] = []
        skipped_count = 0

        for path in sorted(root.rglob("*")):
            relative_path = path.relative_to(root)
            if not path.is_file() or self._is_ignored(relative_path):
                continue
            if self._is_binary_file(path):
                skipped_count += 1
                continue

            content = self._read_text(path)
            if content is None:
                skipped_count += 1
                continue

            parsed_files.append(
                ParsedRepositoryFile(
                    path=path,
                    relative_path=relative_path,
                    content=content,
                    size_bytes=path.stat().st_size,
                )
            )

        return parsed_files, skipped_count

    def chunk_files(self, files: list[ParsedRepositoryFile]) -> list[RepositoryChunk]:
        chunks: list[RepositoryChunk] = []
        for file in files:
            chunks.extend(self._chunk_file(file))
        return chunks

    def index_repository(
        self,
        repository_path: Path | str,
        *,
        collection_name: str | None = None,
        force: bool = False,
    ) -> RepositoryIndexResult:
        root = Path(repository_path).resolve()
        parsed_files, skipped_count = self.parse_repository(root)
        fingerprint = self._fingerprint_files(parsed_files)
        resolved_collection_name = collection_name or self.collection_name_for_path(root)

        manifest = self._read_manifest(resolved_collection_name)
        cached_repository_path = manifest.get("repository_path")
        if (
            not force
            and manifest.get("fingerprint") == fingerprint
            and cached_repository_path == str(root)
        ):
            return RepositoryIndexResult(
                repository_path=root,
                collection_name=resolved_collection_name,
                parsed_file_count=int(manifest.get("parsed_file_count", len(parsed_files))),
                skipped_file_count=int(manifest.get("skipped_file_count", skipped_count)),
                chunk_count=int(manifest.get("chunk_count", 0)),
                fingerprint=fingerprint,
                updated=False,
            )

        chunks = [
            chunk.model_copy(update={"metadata": {**chunk.metadata, "repository_path": str(root)}})
            for chunk in self.chunk_files(parsed_files)
            if chunk.content.strip()
        ]
        vectors = self._embeddings.embed_texts([chunk.content for chunk in chunks])
        embedded_chunks = [
            EmbeddedRepositoryChunk(chunk=chunk, embedding=vector)
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        self._vectors.replace_repository_chunks(
            collection_name=resolved_collection_name,
            repository_path=root,
            chunks=embedded_chunks,
        )
        self._write_manifest(
            resolved_collection_name,
            {
                "repository_path": str(root),
                "fingerprint": fingerprint,
                "parsed_file_count": len(parsed_files),
                "skipped_file_count": skipped_count,
                "chunk_count": len(chunks),
                "updated_at": time.time(),
            },
        )
        return RepositoryIndexResult(
            repository_path=root,
            collection_name=resolved_collection_name,
            parsed_file_count=len(parsed_files),
            skipped_file_count=skipped_count,
            chunk_count=len(chunks),
            fingerprint=fingerprint,
            updated=True,
        )

    def ensure_repository_index(self, repository_path: Path | str) -> RepositoryIndexResult:
        return self.index_repository(repository_path)

    def retrieve_context(
        self,
        question: str,
        *,
        collection_name: str,
        top_k: int = 5,
        filters: RepositorySearchFilters | None = None,
    ) -> list[RetrievedRepositoryContext]:
        query_embedding = self._embeddings.embed_texts([question])[0]
        vector_results = self._vectors.query(
            collection_name=collection_name,
            query_embedding=query_embedding,
            top_k=top_k,
            filters=self._vector_filters(filters),
        )
        return self._rank_results(vector_results)

    def hybrid_search(self, request: RepositorySearchRequest) -> RepositorySearchResult:
        root = Path(request.repository_path).resolve()
        vector_contexts: list[RetrievedRepositoryContext] = []
        try:
            self.ensure_repository_index(root)
            collection_name = self.collection_name_for_path(root)
            vector_contexts = self.retrieve_context(
                request.query,
                collection_name=collection_name,
                top_k=request.top_k,
                filters=request.filters,
            )
        except Exception:
            vector_contexts = []
        lexical_contexts = self._lexical_search(root, request.query, request.filters, request.top_k)
        merged = self._merge_contexts(vector_contexts, lexical_contexts, request.top_k)
        return RepositorySearchResult(
            query=request.query,
            contexts=merged,
            lexical_matches=len(lexical_contexts),
            vector_matches=len(vector_contexts),
        )

    def code_search(self, request: RepositorySearchRequest) -> RepositorySearchResult:
        root = Path(request.repository_path).resolve()
        contexts = self._lexical_search(root, request.query, request.filters, request.top_k)
        return RepositorySearchResult(
            query=request.query,
            contexts=contexts,
            lexical_matches=len(contexts),
            vector_matches=0,
        )

    async def answer_question(self, question_input: RepositoryQuestionInput) -> RepositoryAnswer:
        root = Path(question_input.repository_path).resolve()
        env_answer = self._environment_requirement_answer(
            root,
            question_input.question,
            question_input.top_k,
        )
        if env_answer is not None:
            return env_answer

        flow_answer = self._deterministic_flow_answer(
            root,
            question_input.question,
            question_input.top_k,
        )
        if flow_answer is not None:
            return flow_answer

        deterministic_answer = self._deterministic_summary_answer(
            root,
            question_input.question,
            question_input.top_k,
        )
        if deterministic_answer is not None:
            return deterministic_answer

        filters = RepositorySearchFilters(
            language=question_input.language,
            paths=question_input.paths,
        )
        contexts = self._lexical_search(
            root,
            question_input.question,
            filters,
            question_input.top_k,
        )
        if not contexts:
            contexts = self._repository_overview_context(root, question_input.top_k)
        if not contexts:
            return RepositoryAnswer(
                answer="I could not find relevant repository context to answer this question.",
                citations=[],
                confidence_score=0,
            )
        answer = await self._qa.answer(question=question_input.question, contexts=contexts)
        if self._is_unhelpful_ai_answer(answer.answer):
            fallback = self._deterministic_context_answer(root, question_input.question, contexts)
            if fallback is not None:
                return fallback
        return answer

    def explain_architecture(
        self,
        repository_path: Path | str,
    ) -> RepositoryArchitectureExplanation:
        root = Path(repository_path).resolve()
        project_info = self.detect_frameworks(root)
        search = self.hybrid_search(
            RepositorySearchRequest(
                repository_path=root,
                query="application entrypoint architecture router service database configuration",
                top_k=8,
            )
        )
        directories = self._major_directories(root)
        explanation = self._architecture_summary(project_info, directories, search.contexts)
        return RepositoryArchitectureExplanation(
            repository_path=root,
            languages=[item.name for item in project_info.languages],
            frameworks=[item.name for item in project_info.frameworks],
            entrypoints=project_info.entrypoint_files,
            major_directories=directories,
            explanation=explanation,
            citations=search.contexts,
            confidence_score=0.75 if search.contexts else 0.45,
        )

    def explain_authentication_flow(self, repository_path: Path | str) -> RepositoryFlowExplanation:
        return self._explain_flow(repository_path, "authentication", self.AUTH_TERMS)

    def explain_api_flow(self, repository_path: Path | str) -> RepositoryFlowExplanation:
        return self._explain_flow(repository_path, "api", self.API_TERMS)

    def analyze_dependencies(self, repository_path: Path | str) -> DependencyAnalysis:
        root = Path(repository_path).resolve()
        package_managers: set[str] = set()
        dependencies: list[DependencyItem] = []
        dev_dependencies: list[DependencyItem] = []
        source_files: list[Path] = []

        package_json = root / "package.json"
        if package_json.exists():
            package_managers.add("npm")
            source_files.append(Path("package.json"))
            runtime, dev = self._parse_package_json(package_json)
            dependencies.extend(runtime)
            dev_dependencies.extend(dev)

        pyproject = root / "pyproject.toml"
        if pyproject.exists():
            package_managers.add("pip")
            source_files.append(Path("pyproject.toml"))
            dependencies.extend(self._parse_pyproject(pyproject))

        requirements = root / "requirements.txt"
        if requirements.exists():
            package_managers.add("pip")
            source_files.append(Path("requirements.txt"))
            dependencies.extend(self._parse_requirements(requirements))

        return DependencyAnalysis(
            repository_path=root,
            package_managers=sorted(package_managers),
            dependencies=dependencies,
            dev_dependencies=dev_dependencies,
            source_files=source_files,
        )

    def detect_frameworks(self, repository_path: Path | str) -> ProjectInfo:
        root = Path(repository_path).resolve()
        return RepositoryAgent(file_system_tool=FileSystemTool(workspace_root=root)).analyze()

    def benchmark_retrieval(
        self,
        repository_path: Path | str,
        cases: list[RetrievalBenchmarkCase],
        *,
        top_k: int = 5,
    ) -> RetrievalBenchmarkResult:
        root = Path(repository_path).resolve()
        results: list[dict[str, str | float | int | bool]] = []
        latencies: list[float] = []
        recalls: list[float] = []
        for case in cases:
            started = time.perf_counter()
            search = self.hybrid_search(
                RepositorySearchRequest(
                    repository_path=root,
                    query=case.query,
                    top_k=top_k,
                    filters=RepositorySearchFilters(language=case.language),
                )
            )
            latency_ms = (time.perf_counter() - started) * 1000
            returned_paths = {context.path.as_posix() for context in search.contexts}
            expected = set(case.expected_paths)
            recall = len(returned_paths & expected) / len(expected) if expected else 1.0
            latencies.append(latency_ms)
            recalls.append(recall)
            results.append(
                {
                    "query": case.query,
                    "latency_ms": round(latency_ms, 3),
                    "recall_at_k": round(recall, 3),
                    "expected_count": len(expected),
                    "returned_count": len(returned_paths),
                    "passed": recall > 0,
                }
            )

        return RetrievalBenchmarkResult(
            repository_path=root,
            case_count=len(cases),
            average_latency_ms=round(sum(latencies) / len(latencies), 3) if latencies else 0,
            average_recall_at_k=round(sum(recalls) / len(recalls), 3) if recalls else 0,
            cases=results,
        )

    def _chunk_file(self, file: ParsedRepositoryFile) -> list[RepositoryChunk]:
        language = self._detect_language(file.relative_path)
        tree_sitter_chunks = self._tree_sitter_chunks(file, language)
        if tree_sitter_chunks:
            return tree_sitter_chunks
        return self._line_chunks(file, language)

    @property
    def _embeddings(self) -> EmbeddingProvider:
        if self._embedding_provider is None:
            self._embedding_provider = GeminiEmbeddingProvider(settings=self._settings)
        return self._embedding_provider

    @property
    def _vectors(self) -> VectorStore:
        if self._vector_store is None:
            self._vector_store = ChromaVectorStore(settings=self._settings)
        return self._vector_store

    @property
    def _qa(self) -> RepositoryQuestionAnswerClient:
        if self._qa_client is None:
            self._qa_client = PydanticAIGeminiRepositoryQAClient()
        return self._qa_client

    def _tree_sitter_chunks(
        self,
        file: ParsedRepositoryFile,
        language: str | None,
    ) -> list[RepositoryChunk]:
        if language is None:
            return []
        try:
            from tree_sitter_language_pack import get_parser

            parser = get_parser(language)
        except Exception:
            return []

        source_bytes = file.content.encode("utf-8")
        tree = parser.parse(source_bytes)
        candidates = [
            node for node in tree.root_node.children if node.type in self.STRUCTURAL_NODE_TYPES
        ]
        if not candidates:
            return []

        chunks: list[RepositoryChunk] = []
        for node in candidates:
            content = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")
            if not content.strip():
                continue
            chunks.extend(
                self._bounded_tree_sitter_chunks(
                    file=file,
                    language=language,
                    content=content,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    chunk_type=node.type,
                    symbol_name=self._symbol_name(node, source_bytes),
                )
            )
        return chunks

    def _bounded_tree_sitter_chunks(
        self,
        *,
        file: ParsedRepositoryFile,
        language: str,
        content: str,
        start_line: int,
        end_line: int,
        chunk_type: str,
        symbol_name: str | None,
    ) -> list[RepositoryChunk]:
        if len(content) <= self._chunk_max_chars:
            return [
                RepositoryChunk(
                    id=self._chunk_id(file.relative_path, start_line, end_line, content),
                    path=file.relative_path,
                    content=content,
                    start_line=start_line,
                    end_line=end_line,
                    language=language,
                    chunk_type=chunk_type,
                    symbol_name=symbol_name,
                    metadata={"repository_path": str(file.path.parent)},
                )
            ]
        synthetic_file = file.model_copy(update={"content": content})
        return self._line_chunks(synthetic_file, language, start_line_offset=start_line - 1)

    def _line_chunks(
        self,
        file: ParsedRepositoryFile,
        language: str | None,
        *,
        start_line_offset: int = 0,
    ) -> list[RepositoryChunk]:
        lines = file.content.splitlines()
        if not lines:
            return [
                RepositoryChunk(
                    id=self._chunk_id(file.relative_path, 1, 1, ""),
                    path=file.relative_path,
                    content="",
                    start_line=1,
                    end_line=1,
                    language=language,
                    metadata={"repository_path": str(file.path.parent)},
                )
            ]

        chunks: list[RepositoryChunk] = []
        start_index = 0
        while start_index < len(lines):
            current_lines: list[str] = []
            end_index = start_index
            while end_index < len(lines):
                candidate = "\n".join([*current_lines, lines[end_index]])
                if current_lines and len(candidate) > self._chunk_max_chars:
                    break
                current_lines.append(lines[end_index])
                end_index += 1

            content = "\n".join(current_lines)
            start_line = start_line_offset + start_index + 1
            end_line = start_line_offset + end_index
            chunks.append(
                RepositoryChunk(
                    id=self._chunk_id(file.relative_path, start_line, end_line, content),
                    path=file.relative_path,
                    content=content,
                    start_line=start_line,
                    end_line=end_line,
                    language=language,
                    chunk_type="text",
                    metadata={"repository_path": str(file.path.parent)},
                )
            )
            if end_index >= len(lines):
                break
            start_index = max(end_index - self._chunk_overlap_lines, start_index + 1)

        return chunks

    def _lexical_search(
        self,
        repository_path: Path,
        query: str,
        filters: RepositorySearchFilters,
        top_k: int,
    ) -> list[RetrievedRepositoryContext]:
        files, _ = self.parse_repository(repository_path)
        terms = self._query_terms(query)
        scored: list[tuple[float, RepositoryChunk]] = []
        for file in files:
            language = self._detect_language(file.relative_path)
            for chunk in self._line_chunks(file, language):
                if not self._matches_filters(chunk, filters):
                    continue
                score = self._lexical_score(chunk, terms)
                if score > 0:
                    scored.append((score, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            RetrievedRepositoryContext(
                chunk_id=chunk.id,
                path=chunk.path,
                content=chunk.content,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                language=chunk.language,
                chunk_type=chunk.chunk_type,
                symbol_name=chunk.symbol_name,
                score=score,
            )
            for score, chunk in scored[:top_k]
        ]

    def _native_lexical_search(
        self,
        repository_path: Path,
        query: str,
        filters: RepositorySearchFilters,
        top_k: int,
    ) -> list[RetrievedRepositoryContext]:
        files, _ = self.parse_repository(repository_path)
        terms = self._query_terms(query)
        scored: list[tuple[float, RepositoryChunk]] = []
        for chunk in self.chunk_files(files):
            if not self._matches_filters(chunk, filters):
                continue
            score = self._lexical_score(chunk, terms)
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            RetrievedRepositoryContext(
                chunk_id=chunk.id,
                path=chunk.path,
                content=chunk.content,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                language=chunk.language,
                chunk_type=chunk.chunk_type,
                symbol_name=chunk.symbol_name,
                score=score,
            )
            for score, chunk in scored[:top_k]
        ]

    def _explain_flow(
        self,
        repository_path: Path | str,
        flow_type: str,
        terms: set[str],
    ) -> RepositoryFlowExplanation:
        root = Path(repository_path).resolve()
        search = self.hybrid_search(
            RepositorySearchRequest(repository_path=root, query=" ".join(sorted(terms)), top_k=10)
        )
        relevant = [
            context
            for context in search.contexts
            if terms & set(self._query_terms(f"{context.path.as_posix()} {context.content}"))
        ]
        if not relevant:
            return RepositoryFlowExplanation(
                repository_path=root,
                flow_type=flow_type,
                explanation=f"No {flow_type} flow was found in indexed repository context.",
                citations=[],
                confidence_score=0.2,
            )
        cited = relevant[:8]
        files = ", ".join(context.path.as_posix() for context in cited[:5])
        return RepositoryFlowExplanation(
            repository_path=root,
            flow_type=flow_type,
            explanation=(
                f"The {flow_type} flow appears to be implemented across {files}. "
                "Review the cited chunks in order; they contain the route, handler, middleware, "
                "or client-side calls that matched the flow terms."
            ),
            citations=cited,
            confidence_score=0.72,
        )

    def _parse_package_json(
        self,
        path: Path,
    ) -> tuple[list[DependencyItem], list[DependencyItem]]:
        data = json.loads(path.read_text(encoding="utf-8"))
        runtime = [
            DependencyItem(
                name=name,
                version_constraint=str(version),
                source_file=Path("package.json"),
                ecosystem="npm",
            )
            for name, version in data.get("dependencies", {}).items()
        ]
        dev = [
            DependencyItem(
                name=name,
                version_constraint=str(version),
                source_file=Path("package.json"),
                ecosystem="npm",
                dependency_type="development",
            )
            for name, version in data.get("devDependencies", {}).items()
        ]
        return runtime, dev

    def _parse_pyproject(self, path: Path) -> list[DependencyItem]:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        dependencies: list[DependencyItem] = []
        for item in data.get("project", {}).get("dependencies", []):
            name, version = self._split_python_requirement(str(item))
            dependencies.append(
                DependencyItem(
                    name=name,
                    version_constraint=version,
                    source_file=Path("pyproject.toml"),
                    ecosystem="python",
                )
            )
        return dependencies

    def _parse_requirements(self, path: Path) -> list[DependencyItem]:
        dependencies: list[DependencyItem] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            name, version = self._split_python_requirement(stripped)
            dependencies.append(
                DependencyItem(
                    name=name,
                    version_constraint=version,
                    source_file=Path("requirements.txt"),
                    ecosystem="python",
                )
            )
        return dependencies

    def _architecture_summary(
        self,
        project_info: ProjectInfo,
        directories: list[Path],
        contexts: list[RetrievedRepositoryContext],
    ) -> str:
        languages = ", ".join(item.name for item in project_info.languages) or "unknown languages"
        frameworks = ", ".join(item.name for item in project_info.frameworks) or "no framework"
        entrypoints = ", ".join(path.as_posix() for path in project_info.entrypoint_files) or "none"
        dirs = ", ".join(path.as_posix() for path in directories[:8]) or "flat repository"
        cited = ", ".join(context.path.as_posix() for context in contexts[:5]) or "no citations"
        return (
            f"This repository is primarily {languages} and appears to use {frameworks}. "
            f"Likely entrypoints are {entrypoints}. Major directories are {dirs}. "
            f"The cited architecture context comes from {cited}."
        )

    def _major_directories(self, repository_path: Path) -> list[Path]:
        counts: Counter[Path] = Counter()
        for path in repository_path.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(repository_path)
            if self._is_ignored(relative) or len(relative.parts) < 2:
                continue
            counts[Path(relative.parts[0])] += 1
        return [path for path, _ in counts.most_common(10)]

    def _manifest_path(self, collection_name: str) -> Path:
        path = Path(self._settings.chroma_path).resolve() / "repository_manifests"
        path.mkdir(parents=True, exist_ok=True)
        return path / f"{collection_name}.json"

    def _read_manifest(self, collection_name: str) -> dict[str, Any]:
        path = self._manifest_path(collection_name)
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_manifest(self, collection_name: str, data: dict[str, Any]) -> None:
        self._manifest_path(collection_name).write_text(
            json.dumps(data, indent=2),
            encoding="utf-8",
        )

    def _fingerprint_files(self, files: list[ParsedRepositoryFile]) -> str:
        digest = hashlib.sha256()
        for file in files:
            digest.update(file.relative_path.as_posix().encode("utf-8"))
            digest.update(str(file.size_bytes).encode("utf-8"))
            digest.update(hashlib.sha256(file.content.encode("utf-8")).digest())
        return digest.hexdigest()

    def _rank_results(
        self,
        contexts: list[RetrievedRepositoryContext],
    ) -> list[RetrievedRepositoryContext]:
        return [
            context.model_copy(
                update={
                    "score": (
                        1 / (1 + context.distance)
                        if context.distance is not None and context.score is None
                        else context.score
                    )
                }
            )
            for context in contexts
        ]

    def _merge_contexts(
        self,
        vector_contexts: list[RetrievedRepositoryContext],
        lexical_contexts: list[RetrievedRepositoryContext],
        top_k: int,
    ) -> list[RetrievedRepositoryContext]:
        merged: dict[str, RetrievedRepositoryContext] = {}
        for context in vector_contexts:
            merged[context.chunk_id] = context
        for context in lexical_contexts:
            existing = merged.get(context.chunk_id)
            if existing is None:
                merged[context.chunk_id] = context
            else:
                merged[context.chunk_id] = existing.model_copy(
                    update={"score": (existing.score or 0) + (context.score or 0)}
                )
        return sorted(merged.values(), key=lambda context: context.score or 0, reverse=True)[:top_k]

    def _repository_overview_context(
        self,
        repository_path: Path,
        top_k: int,
    ) -> list[RetrievedRepositoryContext]:
        preferred_names = (
            "README.md",
            "readme.md",
            "package.json",
            "pyproject.toml",
            "requirements.txt",
            "vite.config.js",
            "vite.config.ts",
            "next.config.js",
            "next.config.ts",
        )
        contexts: list[RetrievedRepositoryContext] = []
        seen_paths: set[Path] = set()
        for name in preferred_names:
            path = repository_path / name
            if not path.exists() or not path.is_file() or self._is_binary_file(path):
                continue
            resolved = path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            content = self._read_text(path)
            if not content or not content.strip():
                continue
            relative = path.relative_to(repository_path)
            end_line = min(len(content.splitlines()), 120)
            contexts.append(
                RetrievedRepositoryContext(
                    chunk_id=self._chunk_id(relative, 1, end_line, content),
                    path=relative,
                    content=content[: self._chunk_max_chars],
                    start_line=1,
                    end_line=end_line,
                    language=self._detect_language(relative),
                    chunk_type="overview",
                    score=0.5,
                )
            )
            if len(contexts) >= top_k:
                break
        return contexts

    def _environment_requirement_answer(
        self,
        repository_path: Path,
        question: str,
        top_k: int,
    ) -> RepositoryAnswer | None:
        terms = set(self._query_terms(question))
        if not ({"env", "environment", "variable", "variables", "required", "needed"} & terms):
            return None

        env_files = self._find_env_files(repository_path)
        references = self._find_environment_references(repository_path)
        contexts = self._environment_contexts(repository_path, env_files, references, top_k)
        required_names = sorted({name for _, name, _ in references})

        if env_files or required_names:
            lines = ["Yes, this repository appears to need environment configuration."]
            if env_files:
                env_list = ", ".join(path.as_posix() for path in env_files[:8])
                lines.append(f"- Env/template files found: {env_list}")
            if required_names:
                shown = ", ".join(required_names[:20])
                suffix = (
                    ""
                    if len(required_names) <= 20
                    else f" and {len(required_names) - 20} more"
                )
                lines.append(f"- Environment variables referenced in code: {shown}{suffix}")
            lines.append(
                "- Create the `.env` file in the folder where the relevant service runs, "
                "using any `.env.example` or README guidance as the source of truth."
            )
            confidence = 0.85 if env_files and required_names else 0.7
        else:
            lines = [
                "I did not find evidence that this repository requires a `.env` file.",
                "- No `.env.example` style file was found.",
                "- No common environment-variable references were found in indexed source files.",
            ]
            confidence = 0.55

        return RepositoryAnswer(
            answer="\n".join(lines),
            citations=contexts,
            confidence_score=confidence,
        )

    def _find_env_files(self, repository_path: Path) -> list[Path]:
        names = {
            ".env",
            ".env.example",
            ".env.sample",
            ".env.local.example",
            ".env.template",
            "env.example",
        }
        env_files: list[Path] = []
        for path in repository_path.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(repository_path)
            if self._is_ignored(relative):
                continue
            if path.name.lower() in names:
                env_files.append(relative)
        return sorted(env_files, key=lambda item: item.as_posix())

    def _find_environment_references(self, repository_path: Path) -> list[tuple[Path, str, str]]:
        patterns = [
            re.compile(r"process\.env\.([A-Z0-9_]+)"),
            re.compile(r"process\.env\[['\"]([A-Z0-9_]+)['\"]\]"),
            re.compile(r"import\.meta\.env\.([A-Z0-9_]+)"),
            re.compile(r"os\.getenv\(['\"]([A-Z0-9_]+)['\"]"),
            re.compile(r"getenv\(['\"]([A-Z0-9_]+)['\"]"),
        ]
        references: list[tuple[Path, str, str]] = []
        parsed_files, _ = self.parse_repository(repository_path)
        for file in parsed_files:
            if file.relative_path.name.startswith(".env"):
                continue
            for line in file.content.splitlines():
                for pattern in patterns:
                    for match in pattern.findall(line):
                        references.append((file.relative_path, str(match), line.strip()[:240]))
        return references

    def _environment_contexts(
        self,
        repository_path: Path,
        env_files: list[Path],
        references: list[tuple[Path, str, str]],
        top_k: int,
    ) -> list[RetrievedRepositoryContext]:
        contexts: list[RetrievedRepositoryContext] = []
        for relative in env_files[:top_k]:
            path = repository_path / relative
            content = self._read_text(path) or ""
            contexts.append(
                RetrievedRepositoryContext(
                    chunk_id=self._chunk_id(
                        relative,
                        1,
                        max(1, len(content.splitlines())),
                        content,
                    ),
                    path=relative,
                    content=content[: self._chunk_max_chars],
                    start_line=1,
                    end_line=max(1, len(content.splitlines())),
                    language=self._detect_language(relative),
                    chunk_type="environment",
                    score=0.9,
                )
            )
        remaining = max(0, top_k - len(contexts))
        for relative, name, line in references[:remaining]:
            contexts.append(
                RetrievedRepositoryContext(
                    chunk_id=self._chunk_id(relative, 1, 1, f"{name}:{line}"),
                    path=relative,
                    content=line,
                    start_line=1,
                    end_line=1,
                    language=self._detect_language(relative),
                    chunk_type="environment_reference",
                    symbol_name=name,
                    score=0.75,
                )
            )
        return contexts

    def _deterministic_flow_answer(
        self,
        repository_path: Path,
        question: str,
        top_k: int,
    ) -> RepositoryAnswer | None:
        terms = set(self._query_terms(question))
        if terms & self.AUTH_TERMS:
            flow = self._safe_explain_flow(
                repository_path,
                "authentication",
                self.AUTH_TERMS,
                top_k,
            )
            return RepositoryAnswer(
                answer=flow.explanation,
                citations=flow.citations,
                confidence_score=flow.confidence_score,
            )
        api_phrase = {"api", "endpoint", "route", "request", "response", "backend", "server"}
        if terms & api_phrase:
            flow = self._safe_explain_flow(repository_path, "api", self.API_TERMS, top_k)
            return RepositoryAnswer(
                answer=flow.explanation,
                citations=flow.citations,
                confidence_score=flow.confidence_score,
            )
        return None

    def _safe_explain_flow(
        self,
        repository_path: Path,
        flow_type: str,
        terms: set[str],
        top_k: int,
    ) -> RepositoryFlowExplanation:
        root = Path(repository_path).resolve()
        contexts = self._lexical_search(
            root,
            " ".join(sorted(terms)),
            RepositorySearchFilters(),
            max(top_k, 8),
        )
        relevant = [
            context
            for context in contexts
            if terms & set(self._query_terms(f"{context.path.as_posix()} {context.content}"))
        ]
        if not relevant:
            return RepositoryFlowExplanation(
                repository_path=root,
                flow_type=flow_type,
                explanation=f"No {flow_type} flow was found in repository files.",
                citations=[],
                confidence_score=0.2,
            )
        cited = relevant[:top_k]
        if flow_type == "authentication":
            explanation = self._authentication_flow_summary(cited)
        else:
            explanation = self._api_flow_summary(cited)
        return RepositoryFlowExplanation(
            repository_path=root,
            flow_type=flow_type,
            explanation=explanation,
            citations=cited,
            confidence_score=0.78,
        )

    @staticmethod
    def _authentication_flow_summary(contexts: list[RetrievedRepositoryContext]) -> str:
        files = [context.path.as_posix() for context in contexts]
        joined = "\n".join(f"{context.path.as_posix()}\n{context.content}" for context in contexts)
        signals = []
        lowered = joined.lower()
        if "bcrypt" in lowered:
            signals.append("password hashing/checking with bcrypt")
        if "jwt" in lowered or "jsonwebtoken" in lowered:
            signals.append("JWT token creation or validation")
        if "mongoose" in lowered or "mongodb" in lowered:
            signals.append("MongoDB/Mongoose user storage")
        if "cookie" in lowered:
            signals.append("cookie-based session/token storage")
        if "login" in lowered:
            signals.append("login route handling")
        if "logout" in lowered:
            signals.append("logout route handling")
        if "register" in lowered:
            signals.append("registration route handling")
        signal_text = ", ".join(signals) if signals else "auth-related route and token logic"
        return (
            "Authentication appears to be implemented in the cited repository files.\n\n"
            f"- Main files: {', '.join(files[:8])}\n"
            f"- Detected signals: {signal_text}\n"
            "- Read the cited files in order to follow request handling, credential checks, "
            "token/session creation, and logout behavior."
        )

    @staticmethod
    def _api_flow_summary(contexts: list[RetrievedRepositoryContext]) -> str:
        files = ", ".join(context.path.as_posix() for context in contexts[:8])
        return (
            "API behavior appears to be implemented in the cited route/handler files.\n\n"
            f"- Main files: {files}\n"
            "- Follow the cited route handlers to see request parsing, service/database calls, "
            "and response creation."
        )

    def _deterministic_summary_answer(
        self,
        repository_path: Path,
        question: str,
        top_k: int,
    ) -> RepositoryAnswer | None:
        terms = set(self._query_terms(question))
        stack_terms = {
            "tech",
            "techstack",
            "stack",
            "framework",
            "frameworks",
            "uses",
            "language",
            "languages",
        }
        about_terms = {"about", "overview", "summary", "purpose"}
        asks_stack = bool(terms & stack_terms)
        asks_about = bool(terms & about_terms)
        if not (asks_stack or asks_about):
            return None

        project_info = self.detect_frameworks(repository_path)
        dependencies = self.analyze_dependencies(repository_path)
        contexts = self._repository_overview_context(repository_path, top_k)
        readme = self._readme_excerpt(repository_path)
        languages = _names(project_info.languages)
        frameworks = _names(project_info.frameworks)
        managers = _names(project_info.package_managers)
        build_systems = _names(project_info.build_systems)
        dependency_names = [
            item.name for item in [*dependencies.dependencies, *dependencies.dev_dependencies]
        ][:10]

        lines = [
            f"This repository appears to be {self._repository_purpose(repository_path, readme)}.",
            "",
            "Detected tech stack:",
            f"- Languages: {languages or 'not detected'}",
            f"- Frameworks: {frameworks or 'not detected'}",
            f"- Package managers: {managers or 'not detected'}",
            f"- Build systems: {build_systems or 'not detected'}",
            f"- Docker: {'yes' if project_info.docker.supported else 'no'}",
            f"- CI/CD: {_names(project_info.cicd.providers) or 'not detected'}",
        ]
        if dependency_names:
            lines.append(f"- Key dependencies: {', '.join(dependency_names)}")
        if project_info.entrypoint_files:
            entrypoints = ", ".join(path.as_posix() for path in project_info.entrypoint_files[:5])
            lines.append(f"- Likely entrypoints: {entrypoints}")
        if readme:
            lines.extend(["", f"README signal: {readme}"])

        return RepositoryAnswer(
            answer="\n".join(lines),
            citations=contexts,
            confidence_score=0.8 if contexts or frameworks or languages else 0.45,
        )

    def _deterministic_context_answer(
        self,
        repository_path: Path,
        question: str,
        contexts: list[RetrievedRepositoryContext],
    ) -> RepositoryAnswer | None:
        summary = self._deterministic_summary_answer(repository_path, question, len(contexts) or 5)
        if summary is not None:
            return summary.model_copy(update={"citations": contexts or summary.citations})
        return None

    @staticmethod
    def _is_unhelpful_ai_answer(answer: str) -> bool:
        normalized = answer.strip().lower()
        return (
            not normalized
            or normalized.startswith("repository answer unavailable")
            or "could not complete" in normalized
            or "unavailable from supplied context" in normalized
        )

    def _readme_excerpt(self, repository_path: Path) -> str:
        for name in ("README.md", "readme.md", "Readme.md"):
            path = repository_path / name
            if not path.exists() or not path.is_file():
                continue
            content = self._read_text(path)
            if content is None:
                continue
            for line in content.splitlines():
                stripped = line.strip().lstrip("#").strip()
                if stripped:
                    return stripped[:240]
        return ""

    @staticmethod
    def _repository_purpose(repository_path: Path, readme_excerpt: str) -> str:
        if readme_excerpt:
            return f"about: {readme_excerpt}"
        return f"a local project named {repository_path.name}"

    def _vector_filters(self, filters: RepositorySearchFilters | None) -> dict[str, Any] | None:
        if filters is None:
            return None
        vector_filters: dict[str, Any] = {}
        if filters.language:
            vector_filters["language"] = filters.language
        if filters.chunk_types:
            vector_filters["chunk_type"] = filters.chunk_types
        if len(filters.paths) == 1:
            vector_filters["path"] = filters.paths[0]
        elif filters.paths:
            vector_filters["path"] = filters.paths
        return vector_filters

    def _matches_filters(self, chunk: RepositoryChunk, filters: RepositorySearchFilters) -> bool:
        if filters.language and chunk.language != filters.language:
            return False
        if filters.paths and chunk.path.as_posix() not in filters.paths:
            return False
        return not (filters.chunk_types and chunk.chunk_type not in filters.chunk_types)

    def _lexical_score(self, chunk: RepositoryChunk, terms: list[str]) -> float:
        haystack = f"{chunk.path.as_posix()} {chunk.symbol_name or ''} {chunk.content}".lower()
        return float(sum(haystack.count(term) for term in terms))

    @staticmethod
    def _query_terms(query: str) -> list[str]:
        return [term for term in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(term) > 1]

    @classmethod
    def _is_ignored(cls, relative_path: Path) -> bool:
        return (
            relative_path.name in cls.IGNORED_FILES
            or any(part in cls.IGNORED_DIRS for part in relative_path.parts)
        )

    @classmethod
    def _is_binary_file(cls, path: Path) -> bool:
        if path.suffix.lower() in cls.BINARY_EXTENSIONS:
            return True
        with path.open("rb") as file:
            sample = file.read(4096)
        return b"\x00" in sample

    @classmethod
    def _detect_language(cls, path: Path) -> str | None:
        return cls.LANGUAGE_BY_EXTENSION.get(path.suffix.lower())

    @staticmethod
    def _read_text(path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return None

    @staticmethod
    def _symbol_name(node: Any, source: bytes) -> str | None:
        for child in node.children:
            if child.type in {"identifier", "property_identifier", "type_identifier"}:
                return source[child.start_byte : child.end_byte].decode("utf-8", errors="ignore")
        return None

    @staticmethod
    def _split_python_requirement(requirement: str) -> tuple[str, str | None]:
        match = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)", requirement)
        if match is None:
            return requirement, None
        version = match.group(2).strip() or None
        return match.group(1), version

    @staticmethod
    def _chunk_id(relative_path: Path, start_line: int, end_line: int, content: str) -> str:
        digest = hashlib.sha256(
            f"{relative_path.as_posix()}:{start_line}:{end_line}:{content}".encode()
        ).hexdigest()[:16]
        return f"{relative_path.as_posix()}:{start_line}:{end_line}:{digest}"

    @staticmethod
    def collection_name_for_path(repository_path: Path | str) -> str:
        root = Path(repository_path).resolve()
        digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:16]
        return f"repo_{digest}"


def _names(items: list[Any]) -> str:
    return ", ".join(str(item.name) for item in items)


REPOSITORY_QA_SYSTEM_INSTRUCTIONS = """
You are DevPilot AI's Repository Intelligence assistant.
Answer repository questions only from the retrieved context supplied by the application.
Do not use outside knowledge as evidence.
If the context does not answer the question, say that the repository context is insufficient.
Keep confidence low when the retrieved context is partial or ambiguous.
""".strip()
