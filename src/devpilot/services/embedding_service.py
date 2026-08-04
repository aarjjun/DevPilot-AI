from typing import Protocol

from devpilot.config.settings import Settings, get_settings


class EmbeddingProvider(Protocol):
    """Provider boundary for text embeddings."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class GeminiEmbeddingProvider:
    """Generate embeddings through the Google GenAI Gemini embedding API."""

    def __init__(self, *, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = self._create_client()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        result = self._client.models.embed_content(
            model=self._settings.gemini_embedding_model,
            contents=texts,
        )
        embeddings = getattr(result, "embeddings", None)
        if embeddings is None:
            raise RuntimeError("Gemini embedding response did not include embeddings.")

        vectors: list[list[float]] = []
        for embedding in embeddings:
            values = getattr(embedding, "values", None)
            if values is None:
                raise RuntimeError("Gemini embedding item did not include values.")
            vectors.append([float(value) for value in values])
        return vectors

    def _create_client(self):
        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - dependency is declared in pyproject.
            raise RuntimeError("google-genai is not installed.") from exc

        if self._settings.gemini_api_key:
            return genai.Client(api_key=self._settings.gemini_api_key)
        return genai.Client()

