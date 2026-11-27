"""Semantic policy and control retrieval engine for regulatory obligations (Stage 6)."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.embeddings import EmbeddingProvider, get_embedding_provider
from config.settings import get_settings
from core.policy_vector_store import IndexedChunkRecord, PolicyVectorStore
from database.db import initialize_database
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import ObligationRecord
from utils.exceptions import ValidationError
from utils.logger import get_logger

logger = get_logger("core.policy_retriever")


class RetrievalStatus(str, Enum):
    RETRIEVED = "RETRIEVED"
    NO_RELEVANT_EVIDENCE = "NO_RELEVANT_EVIDENCE"
    NO_POLICIES_IN_REPOSITORY = "NO_POLICIES_IN_REPOSITORY"
    NO_ACTIVE_CHUNKS_INDEXED = "NO_ACTIVE_CHUNKS_INDEXED"


class PolicyRetrievalResult(BaseModel):
    """Ranked internal policy/control evidence retrieved for a regulatory obligation."""

    obligation_id: str
    status: RetrievalStatus
    query_text: str
    results: list[IndexedChunkRecord] = Field(default_factory=list)
    total_active_policies: int = 0
    indexed_chunk_count: int = 0
    warnings: list[str] = Field(default_factory=list)


def build_retrieval_query(obligation: ObligationRecord) -> str:
    """Build a focused semantic retrieval query from obligation requirement and context."""
    parts = [obligation.requirement.strip()]
    if obligation.regulatory_action and obligation.regulatory_action.strip():
        action = obligation.regulatory_action.strip()
        if action.lower() not in obligation.requirement.lower():
            parts.append(f"Action: {action}")
    if obligation.applicable_entity and obligation.applicable_entity.strip():
        parts.append(f"Applicable entity: {obligation.applicable_entity.strip()}")
    if obligation.applicability_conditions and obligation.applicability_conditions.strip():
        parts.append(f"Conditions: {obligation.applicability_conditions.strip()}")
    return " | ".join(parts)


def retrieve_policy_evidence(
    obligation_id: str,
    *,
    top_k: int | None = None,
    min_similarity: float | None = None,
    filters: dict[str, Any] | None = None,
    active_only: bool = True,
    db_path: Path | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_provider: EmbeddingProvider | None = None,
) -> PolicyRetrievalResult:
    """Retrieve ranked internal policy and control evidence for a stored obligation."""
    if not obligation_id or not obligation_id.strip():
        raise ValidationError("obligation_id must not be empty.")

    initialize_database(db_path=db_path)
    obligation = obligation_repo.get_obligation_by_id(obligation_id, db_path=db_path)
    if obligation is None:
        raise ValidationError(f"Obligation not found: {obligation_id}")

    settings = get_settings()
    eff_top_k = top_k if top_k is not None else settings.policy_retrieval_top_k
    eff_min_sim = (
        min_similarity
        if min_similarity is not None
        else settings.policy_retrieval_min_similarity
    )
    query_text = build_retrieval_query(obligation)

    active_policies = policy_repo.get_all_policies(active_only=active_only, db_path=db_path)
    if not active_policies:
        return PolicyRetrievalResult(
            obligation_id=obligation.id,
            status=RetrievalStatus.NO_POLICIES_IN_REPOSITORY,
            query_text=query_text,
            total_active_policies=0,
            indexed_chunk_count=0,
            warnings=["No internal policies or controls have been uploaded to the repository."],
        )

    store = vector_store or PolicyVectorStore()
    indexed_count = store.count()
    if indexed_count == 0:
        return PolicyRetrievalResult(
            obligation_id=obligation.id,
            status=RetrievalStatus.NO_ACTIVE_CHUNKS_INDEXED,
            query_text=query_text,
            total_active_policies=len(active_policies),
            indexed_chunk_count=0,
            warnings=[
                "Policies exist in SQLite, but the vector index is empty. Run reindexing to index chunks."
            ],
        )

    provider = embedding_provider or get_embedding_provider()
    query_vec = provider.embed_query(query_text)
    raw_hits = store.query_chunks(
        query_vec,
        top_k=eff_top_k,
        filters=filters,
        active_only=active_only,
    )

    if not raw_hits:
        return PolicyRetrievalResult(
            obligation_id=obligation.id,
            status=RetrievalStatus.NO_RELEVANT_EVIDENCE,
            query_text=query_text,
            total_active_policies=len(active_policies),
            indexed_chunk_count=indexed_count,
            warnings=["No matching policy sections satisfied the retrieval filters."],
        )

    filtered_hits = [hit for hit in raw_hits if hit.similarity_score >= eff_min_sim]
    warnings: list[str] = []
    if not filtered_hits:
        # Avoid silently discarding borderline candidates when the repository has policies
        # unless similarity is near zero (< 0.05)
        borderline = [hit for hit in raw_hits if hit.similarity_score >= max(0.05, eff_min_sim * 0.5)]
        if borderline:
            warnings.append(
                f"Top hits scored below configured threshold ({eff_min_sim:.2f}); "
                "retaining borderline candidates for Gemini evidence evaluation."
            )
            filtered_hits = borderline
        else:
            return PolicyRetrievalResult(
                obligation_id=obligation.id,
                status=RetrievalStatus.NO_RELEVANT_EVIDENCE,
                query_text=query_text,
                total_active_policies=len(active_policies),
                indexed_chunk_count=indexed_count,
                warnings=[
                    f"Policies exist, but no relevant policy section exceeded minimum similarity ({eff_min_sim:.2f})."
                ],
            )

    logger.debug(
        "Retrieved %d candidate chunk(s) for obligation %s (top_sim=%.3f).",
        len(filtered_hits),
        obligation.id,
        filtered_hits[0].similarity_score,
    )
    return PolicyRetrievalResult(
        obligation_id=obligation.id,
        status=RetrievalStatus.RETRIEVED,
        query_text=query_text,
        results=filtered_hits,
        total_active_policies=len(active_policies),
        indexed_chunk_count=indexed_count,
        warnings=warnings,
    )
