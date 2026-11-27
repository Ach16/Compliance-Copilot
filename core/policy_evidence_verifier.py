"""Independent verification of LLM-cited internal policy evidence quotations (Stage 6)."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field
from utils.fuzzy_compat import fuzz

from ai.models import SupportingEvidenceItem
from config.settings import get_settings
from core.citation_verifier import (
    normalize_for_conservative_comparison,
    normalize_for_exact_comparison,
)
from core.policy_vector_store import IndexedChunkRecord
from database.repositories import policies as policy_repo
from database.schemas import EvidenceVerificationStatus


class PolicyEvidenceVerificationResult(BaseModel):
    """Independent verification outcome for one cited internal policy/control quotation."""

    policy_id: str
    policy_version: int = 1
    chunk_id: str
    section_reference: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    original_quotation: str
    verification_status: EvidenceVerificationStatus
    similarity_score: float | None = Field(default=None, ge=0.0, le=1.0)
    rapidfuzz_score: float | None = Field(default=None, ge=0.0, le=100.0)
    notes: str


def verify_policy_evidence_item(
    evidence_item: SupportingEvidenceItem,
    *,
    retrieved_chunks_by_id: dict[str, IndexedChunkRecord],
    db_path: Path | None = None,
    probable_threshold: float | None = None,
    allow_historical: bool = False,
) -> PolicyEvidenceVerificationResult:
    """Verify a policy evidence quotation against retrieved chunk metadata and SQLite source text."""
    chunk_id = evidence_item.chunk_id.strip()
    policy_id = evidence_item.policy_id.strip()
    quote = evidence_item.relevant_quotation

    retrieved_chunk = retrieved_chunks_by_id.get(chunk_id)
    if retrieved_chunk is None:
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            chunk_id=chunk_id,
            section_reference=evidence_item.section_reference,
            original_quotation=quote,
            verification_status=EvidenceVerificationStatus.UNVERIFIED,
            similarity_score=0.0,
            rapidfuzz_score=0.0,
            notes="Rejected: referenced chunk_id was not part of the retrieved evidence.",
        )

    if retrieved_chunk.policy_id != policy_id:
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            policy_version=retrieved_chunk.policy_version,
            chunk_id=chunk_id,
            section_reference=evidence_item.section_reference or retrieved_chunk.section_number,
            page_number=retrieved_chunk.page_number,
            original_quotation=quote,
            verification_status=EvidenceVerificationStatus.UNVERIFIED,
            similarity_score=0.0,
            rapidfuzz_score=0.0,
            notes=(
                f"Rejected: policy_id '{policy_id}' does not match retrieved chunk's "
                f"policy_id '{retrieved_chunk.policy_id}'."
            ),
        )

    if not quote or not quote.strip():
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            policy_version=retrieved_chunk.policy_version,
            chunk_id=chunk_id,
            section_reference=evidence_item.section_reference or retrieved_chunk.section_number,
            page_number=retrieved_chunk.page_number,
            original_quotation="",
            verification_status=EvidenceVerificationStatus.MISSING_EVIDENCE,
            similarity_score=None,
            rapidfuzz_score=None,
            notes="No supporting quotation was supplied.",
        )

    # Prefer authoritative SQLite chunk/policy text when available
    authoritative_text = retrieved_chunk.chunk_text
    policy_version = retrieved_chunk.policy_version
    page_number = retrieved_chunk.page_number
    section_ref = (
        evidence_item.section_reference
        or retrieved_chunk.section_number
        or retrieved_chunk.section_title
    )

    if db_path is not None:
        db_policy = policy_repo.get_policy_by_id(policy_id, db_path=db_path)
        db_chunk = policy_repo.get_policy_chunk_by_id(chunk_id, db_path=db_path)
        if db_policy is not None:
            policy_version = db_policy.version_number
            if not db_policy.is_active_version and not allow_historical:
                return PolicyEvidenceVerificationResult(
                    policy_id=policy_id,
                    policy_version=policy_version,
                    chunk_id=chunk_id,
                    section_reference=section_ref,
                    page_number=page_number,
                    original_quotation=quote,
                    verification_status=EvidenceVerificationStatus.UNVERIFIED,
                    similarity_score=0.0,
                    rapidfuzz_score=0.0,
                    notes=(
                        f"Rejected: policy version {policy_version} is inactive/superseded "
                        "and historical analysis is disabled."
                    ),
                )
        if db_chunk is not None:
            authoritative_text = db_chunk.chunk_text
            page_number = db_chunk.page_number or page_number
            section_ref = section_ref or db_chunk.section_number or db_chunk.section_title
        elif db_policy is not None:
            authoritative_text = db_policy.text

    # Step 1: Exact whitespace-normalized verification
    exact_quote = normalize_for_exact_comparison(quote)
    exact_source = normalize_for_exact_comparison(authoritative_text)
    if exact_quote in exact_source:
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            policy_version=policy_version,
            chunk_id=chunk_id,
            section_reference=section_ref,
            page_number=page_number,
            original_quotation=quote,
            verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            similarity_score=1.0,
            rapidfuzz_score=100.0,
            notes="Exact policy quotation verified against stored policy text.",
        )

    # Step 2: Conservative Unicode + PDF hyphen-wrap verification
    cons_quote = normalize_for_conservative_comparison(quote)
    cons_quote_hyphen = normalize_for_conservative_comparison(quote, keep_wrap_hyphen=True)
    cons_src_joined = normalize_for_conservative_comparison(authoritative_text)
    cons_src_hyphen = normalize_for_conservative_comparison(
        authoritative_text, keep_wrap_hyphen=True
    )
    if (
        cons_quote in cons_src_joined
        or cons_quote_hyphen in cons_src_hyphen
        or cons_quote in cons_src_hyphen
    ):
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            policy_version=policy_version,
            chunk_id=chunk_id,
            section_reference=section_ref,
            page_number=page_number,
            original_quotation=quote,
            verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            similarity_score=1.0,
            rapidfuzz_score=100.0,
            notes="Exact policy quotation verified after conservative whitespace/Unicode normalization.",
        )

    # Step 3: RapidFuzz similarity (never labeled EXACT_MATCH)
    threshold = (
        probable_threshold
        if probable_threshold is not None
        else get_settings().policy_evidence_probable_threshold
    )
    alignment = fuzz.partial_ratio_alignment(cons_quote, cons_src_joined)
    rf_score = float(alignment.score) if alignment is not None else 0.0
    if len(cons_quote) < 6 and rf_score < 100.0:
        rf_score = min(rf_score, threshold - 1.0)

    sim_score = round(min(max(rf_score / 100.0, 0.0), 1.0), 4)
    rounded_rf = round(rf_score, 2)

    if rf_score >= threshold:
        return PolicyEvidenceVerificationResult(
            policy_id=policy_id,
            policy_version=policy_version,
            chunk_id=chunk_id,
            section_reference=section_ref,
            page_number=page_number,
            original_quotation=quote,
            verification_status=EvidenceVerificationStatus.PROBABLE_MATCH,
            similarity_score=sim_score,
            rapidfuzz_score=rounded_rf,
            notes=f"Probable policy match (RapidFuzz={rounded_rf}%); requires human review.",
        )

    return PolicyEvidenceVerificationResult(
        policy_id=policy_id,
        policy_version=policy_version,
        chunk_id=chunk_id,
        section_reference=section_ref,
        page_number=page_number,
        original_quotation=quote,
        verification_status=EvidenceVerificationStatus.UNVERIFIED,
        similarity_score=sim_score,
        rapidfuzz_score=rounded_rf,
        notes=f"Policy quotation unverified (RapidFuzz={rounded_rf}% < {threshold}%).",
    )
