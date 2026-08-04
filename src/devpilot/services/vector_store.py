import shutil
import time
from pathlib import Path
from typing import Any, Protocol

from loguru import logger

from devpilot.config.settings import Settings, get_settings
from devpilot.schemas.repository_intelligence import (
    EmbeddedRepositoryChunk,
    RetrievedRepositoryContext,
)


class VectorStore(Protocol):
    """Vector storage boundary for repository intelligence."""

    def upsert_chunks(
        self,
        *,
        collection_name: str,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None: ...

    def replace_repository_chunks(
        self,
        *,
        collection_name: str,
        repository_path: Path,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None: ...

    def query(
        self,
        *,
        collection_name: str,
        query_embedding: list[float],
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievedRepositoryContext]: ...


class ChromaVectorStore:
    """ChromaDB-backed vector store using explicit embeddings."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        persist_path: Path | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._persist_path = persist_path or Path(self._settings.chroma_path)
        self._client = self._create_client()

    def upsert_chunks(
        self,
        *,
        collection_name: str,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None:
        if not chunks:
            return

        collection = self._client.get_or_create_collection(name=collection_name)
        collection.upsert(
            ids=[chunk.chunk.id for chunk in chunks],
            embeddings=[chunk.embedding for chunk in chunks],
            documents=[chunk.chunk.content for chunk in chunks],
            metadatas=[
                {
                    "path": chunk.chunk.path.as_posix(),
                    "start_line": chunk.chunk.start_line,
                    "end_line": chunk.chunk.end_line,
                    "language": chunk.chunk.language or "",
                    "chunk_type": chunk.chunk.chunk_type,
                    "symbol_name": chunk.chunk.symbol_name or "",
                    **{
                        key: value
                        for key, value in chunk.chunk.metadata.items()
                        if isinstance(value, str | int | float | bool)
                    },
                }
                for chunk in chunks
            ],
        )

    def replace_repository_chunks(
        self,
        *,
        collection_name: str,
        repository_path: Path,
        chunks: list[EmbeddedRepositoryChunk],
    ) -> None:
        collection = self._client.get_or_create_collection(name=collection_name)
        try:
            collection.delete(where={"repository_path": str(repository_path)})
        except Exception:
            # Chroma raises when no ids match on some versions; an empty collection is fine here.
            pass
        self.upsert_chunks(collection_name=collection_name, chunks=chunks)

    def query(
        self,
        *,
        collection_name: str,
        query_embedding: list[float],
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievedRepositoryContext]:
        collection = self._client.get_or_create_collection(name=collection_name)
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            where=self._build_where(filters),
        )

        ids = self._first_result_list(results.get("ids"))
        documents = self._first_result_list(results.get("documents"))
        metadatas = self._first_result_list(results.get("metadatas"))
        distances = self._first_result_list(results.get("distances"))

        contexts: list[RetrievedRepositoryContext] = []
        for index, chunk_id in enumerate(ids):
            metadata = metadatas[index] if index < len(metadatas) else {}
            contexts.append(
                RetrievedRepositoryContext(
                    chunk_id=str(chunk_id),
                    path=Path(str(metadata.get("path", ""))),
                    content=str(documents[index]),
                    start_line=int(metadata.get("start_line", 1)),
                    end_line=int(metadata.get("end_line", 1)),
                    distance=float(distances[index]) if index < len(distances) else None,
                    language=str(metadata.get("language") or "") or None,
                    chunk_type=str(metadata.get("chunk_type") or "") or None,
                    symbol_name=str(metadata.get("symbol_name") or "") or None,
                )
            )
        return contexts

    def _create_client(self):
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - dependency is declared in pyproject.
            raise RuntimeError("chromadb is not installed.") from exc

        self._persist_path.mkdir(parents=True, exist_ok=True)
        try:
            return chromadb.PersistentClient(path=str(self._persist_path))
        except ValueError as exc:
            if not self._is_tenant_metadata_error(exc):
                raise
            logger.warning(
                "ChromaDB tenant metadata is invalid; quarantining local index at {}",
                self._persist_path,
            )
            self._quarantine_persist_path()
            self._clear_chroma_system_cache(chromadb)
            self._persist_path.mkdir(parents=True, exist_ok=True)
            return chromadb.PersistentClient(path=str(self._persist_path))

    @staticmethod
    def _is_tenant_metadata_error(exc: ValueError) -> bool:
        message = str(exc)
        return "Could not connect to tenant" in message and "default_tenant" in message

    def _quarantine_persist_path(self) -> None:
        if not self._persist_path.exists() or not any(self._persist_path.iterdir()):
            return

        timestamp = int(time.time())
        base_backup_path = self._persist_path.with_name(
            f"{self._persist_path.name}.corrupt-{timestamp}"
        )
        backup_path = base_backup_path
        suffix = 1
        while backup_path.exists():
            backup_path = base_backup_path.with_name(f"{base_backup_path.name}-{suffix}")
            suffix += 1

        shutil.move(str(self._persist_path), str(backup_path))
        logger.warning("Moved invalid ChromaDB index to {}", backup_path)

    @staticmethod
    def _clear_chroma_system_cache(chromadb_module: Any) -> None:
        try:
            chromadb_module.api.client.SharedSystemClient.clear_system_cache()
        except Exception:
            logger.debug("ChromaDB system cache clear was unavailable", exc_info=True)

    @staticmethod
    def _first_result_list(value: Any) -> list[Any]:
        if not value:
            return []
        first = value[0]
        return list(first) if first else []

    @staticmethod
    def _build_where(filters: dict[str, Any] | None) -> dict[str, Any] | None:
        if not filters:
            return None
        clauses: list[dict[str, Any]] = []
        for key, value in filters.items():
            if value in (None, "", []):
                continue
            if isinstance(value, list):
                clauses.append({key: {"$in": value}})
            else:
                clauses.append({key: value})
        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}
