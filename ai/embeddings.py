"""Local Sentence Transformers embedding provider (`BAAI/bge-small-en-v1.5`).

Model weights are loaded lazily on first embedding call and cached in-process on CPU,
never at module import time. Supports injectable model backends for offline unit tests.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from config.settings import get_settings
from utils.exceptions import ValidationError, VectorStoreError
from utils.logger import get_logger

logger = get_logger("ai.embeddings")

_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_MODEL_CACHE: dict[str, Any] = {}
_CACHE_LOCK = threading.Lock()


def get_configured_embedding_model() -> str:
    """Return the configured Sentence Transformers embedding model identifier."""
    return get_settings().embedding_model


def clear_embedding_model_cache() -> None:
    """Clear the cached embedding model instance (primarily for testing)."""
    with _CACHE_LOCK:
        _MODEL_CACHE.clear()


class EmbeddingProvider:
    """Local CPU embedding provider wrapping `sentence_transformers.SentenceTransformer`."""

    def __init__(
        self,
        model_name: str | None = None,
        *,
        model_loader: Callable[[str], Any] | None = None,
    ) -> None:
        self._model_name = (model_name or get_configured_embedding_model()).strip()
        if not self._model_name:
            raise VectorStoreError("Embedding model name must not be empty.")
        self._model_loader = model_loader
        self._dimension: int | None = None

    @property
    def model_name(self) -> str:
        return self._model_name

    def _default_load_model(self, name: str) -> Any:
        try:
            from sentence_transformers import SentenceTransformer

            logger.info("Loading local embedding model '%s' on CPU...", name)
            model = SentenceTransformer(name, device="cpu")
            logger.info("Loaded embedding model '%s' successfully.", name)
            return model
        except Exception as exc:
            logger.exception("Failed to load embedding model '%s': %s", name, exc)
            raise VectorStoreError(
                f"Failed to load local embedding model '{name}': {exc}"
            ) from exc

    def get_model(self) -> Any:
        """Lazily load and cache the embedding model instance."""
        if self._model_loader is not None:
            # Custom injected loader is cached per provider instance
            if not hasattr(self, "_injected_model"):
                try:
                    self._injected_model = self._model_loader(self._model_name)
                except Exception as exc:
                    raise VectorStoreError(
                        f"Failed to load embedding model '{self._model_name}': {exc}"
                    ) from exc
            return self._injected_model

        with _CACHE_LOCK:
            if self._model_name not in _MODEL_CACHE:
                _MODEL_CACHE[self._model_name] = self._default_load_model(self._model_name)
            return _MODEL_CACHE[self._model_name]

    def _encode(self, texts: list[str], *, batch_size: int = 32) -> list[list[float]]:
        if not texts:
            raise ValidationError("Cannot generate embeddings for an empty input list.")
        for idx, item in enumerate(texts):
            if not item or not item.strip():
                raise ValidationError(f"Cannot generate embedding for empty text at index {idx}.")

        model = self.get_model()
        try:
            raw_vectors = model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        except Exception as exc:
            logger.exception("Embedding generation failed (%s): %s", self._model_name, exc)
            raise VectorStoreError(f"Embedding generation failed: {exc}") from exc

        vectors: list[list[float]] = []
        for vec in raw_vectors:
            if hasattr(vec, "tolist"):
                converted = [float(x) for x in vec.tolist()]
            else:
                converted = [float(x) for x in vec]
            if not converted:
                raise VectorStoreError("Embedding model returned an empty vector.")
            if self._dimension is None:
                self._dimension = len(converted)
            elif len(converted) != self._dimension:
                raise VectorStoreError(
                    f"Inconsistent embedding dimension: expected {self._dimension}, got {len(converted)}."
                )
            vectors.append(converted)

        return vectors

    def embed_documents(
        self, texts: list[str], *, batch_size: int = 32
    ) -> list[list[float]]:
        """Generate normalized embeddings for policy document chunks."""
        return self._encode(texts, batch_size=batch_size)

    def embed_query(self, query: str) -> list[float]:
        """Generate a normalized embedding for a semantic retrieval query.

        Follows BAAI BGE recommendation by prepending the retrieval query prefix when using BGE models.
        """
        if not query or not query.strip():
            raise ValidationError("Query text for embedding must not be empty.")
        cleaned = query.strip()
        if "bge" in self._model_name.lower() and not cleaned.startswith(_BGE_QUERY_PREFIX):
            prepared = f"{_BGE_QUERY_PREFIX}{cleaned}"
        else:
            prepared = cleaned
        return self._encode([prepared], batch_size=1)[0]


_default_provider: EmbeddingProvider | None = None


def get_embedding_provider(model_name: str | None = None) -> EmbeddingProvider:
    """Return a reusable EmbeddingProvider for the configured model."""
    global _default_provider
    target = (model_name or get_configured_embedding_model()).strip()
    if _default_provider is None or _default_provider.model_name != target:
        _default_provider = EmbeddingProvider(model_name=target)
    return _default_provider


def embed_texts(texts: list[str], *, batch_size: int = 32) -> list[list[float]]:
    """Generate vector embeddings for input texts using the configured local model."""
    return get_embedding_provider().embed_documents(texts, batch_size=batch_size)
