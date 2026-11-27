"""Gemini-backed obligation-to-policy mapping evaluation (Stage 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.embeddings import EmbeddingProvider
from ai.models import PolicyMappingResponse, SupportingEvidenceItem
from ai.prompt_manager import PromptManager
from config.settings import get_settings
from core.llm import LLMService, get_llm_service
from core.policy_evidence_verifier import (
    PolicyEvidenceVerificationResult,
    verify_policy_evidence_item,
)
from core.policy_retriever import RetrievalStatus, retrieve_policy_evidence
from core.policy_vector_store import IndexedChunkRecord, PolicyVectorStore
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    CitationStatus,
    CoverageStatus,
    EvidenceVerificationStatus,
)
from utils.exceptions import LLMNotConfiguredError, LLMProviderError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.policy_mapper")


class ObligationMappingEvaluation(BaseModel):
    """Complete verified evaluation of how internal policies/controls cover an obligation."""

    obligation_id: str
    coverage_status: CoverageStatus
    coverage_explanation: str
    covered_components: list[str] = Field(default_factory=list)
    uncovered_components: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    mapping_notes: list[str] = Field(default_factory=list)
    retrieval_status: RetrievalStatus
    retrieved_chunks: list[IndexedChunkRecord] = Field(default_factory=list)
    verified_evidence: list[PolicyEvidenceVerificationResult] = Field(default_factory=list)
    evidence_verification_failures: int = 0
    requires_review: bool = False
    warnings: list[str] = Field(default_factory=list)


def _format_retrieved_evidence_block(chunks: list[IndexedChunkRecord]) -> str:
    blocks: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        blocks.append(
            f"[Candidate #{idx} | policy_id: {ch.policy_id} | chunk_id: {ch.chunk_id} | "
            f"Policy: {ch.policy_title} (v{ch.policy_version}, {ch.source_type}) | "
            f"Section: {ch.section_number or 'N/A'} {ch.section_title or ''} | "
            f"Page: {ch.page_number or 'N/A'} | Department: {ch.department or 'N/A'} | "
            f"Owner Role: {ch.owner_role or 'N/A'} | Retrieval Similarity: {ch.similarity_score:.4f}]\n"
            f"{ch.chunk_text}"
        )
    return "\n\n---\n\n".join(blocks)


def map_obligation_to_policies(
    obligation_id: str,
    *,
    top_k: int | None = None,
    min_similarity: float | None = None,
    filters: dict[str, Any] | None = None,
    db_path: Path | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    llm_service: LLMService | None = None,
    prompt_manager: PromptManager | None = None,
) -> ObligationMappingEvaluation:
    """Retrieve internal policy evidence for `obligation_id`, evaluate via Gemini, and verify quotes."""
    if not obligation_id or not obligation_id.strip():
        raise ValidationError("obligation_id must not be empty.")

    initialize_database(db_path=db_path)
    obligation = obligation_repo.get_obligation_by_id(obligation_id, db_path=db_path)
    if obligation is None:
        raise ValidationError(f"Obligation not found: {obligation_id}")

    clause = clause_repo.get_clause_by_id(obligation.clause_id, db_path=db_path)
    document = (
        doc_repo.get_document_by_id(clause.document_id, db_path=db_path)
        if clause is not None
        else None
    )

    warnings: list[str] = []
    if obligation.citation_status != CitationStatus.EXACT_MATCH:
        warnings.append(
            f"Regulatory citation status is '{obligation.citation_status.value}'; "
            "mapping is exploratory and flagged for human review."
        )

    retrieval = retrieve_policy_evidence(
        obligation_id,
        top_k=top_k,
        min_similarity=min_similarity,
        filters=filters,
        active_only=True,
        db_path=db_path,
        vector_store=vector_store,
        embedding_provider=embedding_provider,
    )
    warnings.extend(retrieval.warnings)

    if retrieval.status != RetrievalStatus.RETRIEVED or not retrieval.results:
        explanation_map = {
            RetrievalStatus.NO_POLICIES_IN_REPOSITORY: (
                "No internal policies or controls are available in the repository to evaluate this obligation."
            ),
            RetrievalStatus.NO_ACTIVE_CHUNKS_INDEXED: (
                "Internal policies exist in SQLite, but no active chunks are indexed in ChromaDB."
            ),
            RetrievalStatus.NO_RELEVANT_EVIDENCE: (
                "Policy search returned no relevant passages matching this obligation; "
                "manual review is required rather than assuming non-compliance."
            ),
        }
        return ObligationMappingEvaluation(
            obligation_id=obligation.id,
            coverage_status=CoverageStatus.UNCLEAR,
            coverage_explanation=explanation_map.get(
                retrieval.status, "No policy evidence retrieved."
            ),
            uncovered_components=[obligation.requirement],
            uncertainties=list(retrieval.warnings),
            retrieval_status=retrieval.status,
            retrieved_chunks=[],
            verified_evidence=[],
            requires_review=True,
            warnings=warnings,
        )

    settings = get_settings()
    service = llm_service or get_llm_service(settings)
    if not service.get_health_status().available:
        raise LLMNotConfiguredError(
            service.get_health_status().status_message
            or "Gemini LLM service is unavailable; policy mapping cannot proceed."
        )

    pm = prompt_manager or PromptManager()
    source_ref = (
        f"{document.title if document else 'Unknown Document'} | "
        f"Clause {clause.clause_number or 'Unnumbered'} | "
        f"Page {obligation.source_page_number or (clause.page_number if clause else 'N/A')}"
    )
    rendered_prompt = pm.render_prompt(
        "policy_mapping.txt",
        {
            "obligation_id": obligation.id,
            "requirement": obligation.requirement,
            "obligation_type": obligation.obligation_type.value,
            "regulatory_action": obligation.regulatory_action or "Not specified",
            "applicable_entity": obligation.applicable_entity or "Not specified",
            "applicability_conditions": obligation.applicability_conditions or "None stated",
            "deadline_text": obligation.deadline_text or "Not specified",
            "deadline_date": obligation.deadline_date or "N/A",
            "deadline_type": obligation.deadline_type.value,
            "citation_status": obligation.citation_status.value,
            "source_quote": obligation.source_quote,
            "source_reference": source_ref,
            "retrieved_evidence": _format_retrieved_evidence_block(retrieval.results),
        },
    )

    llm_resp = service.generate_structured(rendered_prompt, PolicyMappingResponse)
    if not llm_resp.success or llm_resp.parsed_data is None:
        err_msg = llm_resp.error or "; ".join(llm_resp.validation_errors) or "LLM mapping failed."
        raise LLMProviderError(err_msg)

    parsed = llm_resp.parsed_data
    chunks_by_id = {ch.chunk_id: ch for ch in retrieval.results}
    verified_items: list[PolicyEvidenceVerificationResult] = []
    verification_failures = 0

    for item in parsed.supporting_evidence:
        ver_res = verify_policy_evidence_item(
            item,
            retrieved_chunks_by_id=chunks_by_id,
            db_path=db_path,
        )
        verified_items.append(ver_res)
        if ver_res.verification_status != EvidenceVerificationStatus.EXACT_MATCH:
            verification_failures += 1
            warnings.append(
                f"Evidence verification issue for chunk '{item.chunk_id}': {ver_res.notes}"
            )

    # If the model claimed FULL_COVERAGE or PARTIAL_COVERAGE but returned zero verified evidence items,
    # flag for human review and downgrade unsupported confidence warning.
    requires_review = (
        verification_failures > 0
        or parsed.coverage_status == CoverageStatus.UNCLEAR
        or obligation.citation_status != CitationStatus.EXACT_MATCH
        or obligation.ambiguity_flag
        or (
            parsed.coverage_status in {CoverageStatus.FULL_COVERAGE, CoverageStatus.PARTIAL_COVERAGE}
            and not any(
                v.verification_status == EvidenceVerificationStatus.EXACT_MATCH
                for v in verified_items
            )
        )
    )
    if (
        parsed.coverage_status in {CoverageStatus.FULL_COVERAGE, CoverageStatus.PARTIAL_COVERAGE}
        and not verified_items
    ):
        warnings.append(
            "LLM indicated coverage without citing supporting policy chunks; flagged for review."
        )

    return ObligationMappingEvaluation(
        obligation_id=obligation.id,
        coverage_status=parsed.coverage_status,
        coverage_explanation=parsed.coverage_explanation,
        covered_components=parsed.covered_components,
        uncovered_components=parsed.uncovered_components,
        uncertainties=parsed.uncertainties,
        conflicting_evidence=parsed.conflicting_evidence,
        mapping_notes=parsed.mapping_notes,
        retrieval_status=retrieval.status,
        retrieved_chunks=retrieval.results,
        verified_evidence=verified_items,
        evidence_verification_failures=verification_failures,
        requires_review=requires_review,
        warnings=warnings,
    )
