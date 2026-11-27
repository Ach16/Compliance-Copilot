"""Offline unit tests for local HuggingFace/BGE embedding generation (Stage 6)."""

from __future__ import annotations

from typing import Any

import pytest

from ai.embeddings import EmbeddingProvider, clear_embedding_model_cache
from utils.exceptions import ValidationError, VectorStoreError


class _FakeVector:
    def __init__(self, values: list[float]) -> None:
        self._values = values

    def tolist(self) -> list[float]:
        return list(self._values)


class _FakeSentenceTransformer:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.calls: list[dict[str, Any]] = []

    def encode(
        self,
        texts: list[str],
        *,
        batch_size: int = 32,
        normalize_embeddings: bool = True,
        show_progress_bar: bool = False,
        convert_to_numpy: bool = True,
    ) -> list[_FakeVector]:
        self.calls.append(
            {
                "texts": list(texts),
                "batch_size": batch_size,
                "normalize_embeddings": normalize_embeddings,
                "show_progress_bar": show_progress_bar,
            }
        )
        return [_FakeVector([float(len(t)), 1.0, 0.5, 0.25]) for t in texts]


def test_lazy_initialization_model_reuse_and_dimensions() -> None:
    clear_embedding_model_cache()
    load_count = {"n": 0}
    created_models: list[_FakeSentenceTransformer] = []

    def fake_loader(name: str) -> _FakeSentenceTransformer:
        load_count["n"] += 1
        model = _FakeSentenceTransformer(name)
        created_models.append(model)
        return model

    provider = EmbeddingProvider(model_name="BAAI/bge-small-en-v1.5", model_loader=fake_loader)
    # Lazy init: loader must not run before first embed call
    assert load_count["n"] == 0

    vecs1 = provider.embed_documents(["Policy clause A", "Policy clause B"], batch_size=8)
    vecs2 = provider.embed_documents(["Policy clause C"])

    assert load_count["n"] == 1
    assert len(vecs1) == 2
    assert len(vecs2) == 1
    assert len(vecs1[0]) == len(vecs1[1]) == len(vecs2[0]) == 4
    assert created_models[0].calls[0]["batch_size"] == 8
    assert created_models[0].calls[0]["normalize_embeddings"] is True


def test_bge_query_prefix_applied_for_queries_only() -> None:
    clear_embedding_model_cache()
    fake = _FakeSentenceTransformer("BAAI/bge-small-en-v1.5")
    provider = EmbeddingProvider(model_name="BAAI/bge-small-en-v1.5", model_loader=lambda _: fake)

    q_vec = provider.embed_query("Every regulated entity shall review info security annually.")
    assert len(q_vec) == 4
    encoded_query = fake.calls[0]["texts"][0]
    assert encoded_query.startswith("Represent this sentence for searching relevant passages: ")

    provider.embed_documents(["Raw policy document chunk"])
    encoded_doc = fake.calls[1]["texts"][0]
    assert encoded_doc == "Raw policy document chunk"


def test_empty_input_and_model_load_failure_handling() -> None:
    clear_embedding_model_cache()
    provider = EmbeddingProvider(
        model_name="BAAI/bge-small-en-v1.5",
        model_loader=lambda name: _FakeSentenceTransformer(name),
    )

    with pytest.raises(ValidationError, match="empty"):
        provider.embed_documents([])

    with pytest.raises(ValidationError, match="empty"):
        provider.embed_documents(["Valid", "   "])

    with pytest.raises(ValidationError, match="empty"):
        provider.embed_query("   ")

    def failing_loader(name: str) -> Any:
        raise RuntimeError(f"Cannot load offline weights for {name}")

    failing = EmbeddingProvider(model_name="BAAI/bge-small-en-v1.5", model_loader=failing_loader)
    with pytest.raises(VectorStoreError, match="Failed to load embedding model"):
        failing.embed_query("Test query")
