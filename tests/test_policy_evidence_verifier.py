"""Tests for independent verification of cited internal policy evidence (Stage 6)."""

from __future__ import annotations

from pathlib import Path

from ai.models import SupportingEvidenceItem
from core.policy_evidence_verifier import verify_policy_evidence_item
from core.policy_ingest import get_chunks_for_policy, ingest_policy_document
from core.policy_vector_store import IndexedChunkRecord
from database.db import initialize_database
from database.schemas import EvidenceVerificationStatus


def _chunk(
    chunk_id: str = "chk-1",
    policy_id: str = "pol-1",
    version: int = 1,
    text: str = "Every business unit shall enforce hardware MFA and review security-\nrelated access quarterly.",
) -> IndexedChunkRecord:
    return IndexedChunkRecord(
        chunk_id=chunk_id,
        policy_id=policy_id,
        policy_title="Access Policy",
        policy_version=version,
        source_type="Policy",
        section_number="2.1",
        page_number=4,
        is_active_version=True,
        chunk_text=text,
        similarity_score=0.91,
    )


def test_exact_match_and_conservative_whitespace_wrap_match() -> None:
    chunk = _chunk()
    by_id = {chunk.chunk_id: chunk}

    exact = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="pol-1",
            chunk_id="chk-1",
            section_reference="2.1",
            relevant_quotation="Every business unit shall enforce hardware MFA",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert exact.verification_status == EvidenceVerificationStatus.EXACT_MATCH
    assert exact.similarity_score == 1.0
    assert exact.page_number == 4

    wrapped = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="pol-1",
            chunk_id="chk-1",
            section_reference="2.1",
            relevant_quotation="enforce   hardware MFA and review securityrelated access quarterly.",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert wrapped.verification_status == EvidenceVerificationStatus.EXACT_MATCH


def test_probable_match_uses_rapidfuzz_and_never_labeled_exact() -> None:
    chunk = _chunk(
        text="The Chief Information Security Officer shall establish and review the information security policy annually."
    )
    by_id = {chunk.chunk_id: chunk}

    # Minor wording difference triggers PROBABLE_MATCH, never EXACT_MATCH
    probable = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="pol-1",
            chunk_id="chk-1",
            relevant_quotation="Chief Information Security Officer shall establish and review the security policy annually.",
        ),
        retrieved_chunks_by_id=by_id,
        probable_threshold=85.0,
    )
    assert probable.verification_status == EvidenceVerificationStatus.PROBABLE_MATCH
    assert probable.verification_status != EvidenceVerificationStatus.EXACT_MATCH
    assert probable.rapidfuzz_score is not None and probable.rapidfuzz_score >= 85.0


def test_unverified_hallucinated_quote_invalid_chunk_and_policy_mismatch() -> None:
    chunk = _chunk()
    by_id = {chunk.chunk_id: chunk}

    hallucinated = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="pol-1",
            chunk_id="chk-1",
            relevant_quotation="Zero trust satellite quantum encryption is deployed across every endpoint daily.",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert hallucinated.verification_status == EvidenceVerificationStatus.UNVERIFIED

    invalid_chunk = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="pol-1",
            chunk_id="nonexistent-chunk",
            relevant_quotation="Every business unit shall enforce hardware MFA",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert invalid_chunk.verification_status == EvidenceVerificationStatus.UNVERIFIED
    assert "not part of the retrieved evidence" in invalid_chunk.notes

    policy_mismatch = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id="wrong-policy-id",
            chunk_id="chk-1",
            relevant_quotation="Every business unit shall enforce hardware MFA",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert policy_mismatch.verification_status == EvidenceVerificationStatus.UNVERIFIED
    assert "does not match" in policy_mismatch.notes


def test_missing_quotation_and_inactive_policy_version_rejection(tmp_path: Path) -> None:
    chunk = _chunk()
    by_id = {chunk.chunk_id: chunk}

    missing = verify_policy_evidence_item(
        SupportingEvidenceItem.model_construct(
            policy_id="pol-1",
            chunk_id="chk-1",
            section_reference="2.1",
            relevant_quotation="   ",
        ),
        retrieved_chunks_by_id=by_id,
    )
    assert missing.verification_status == EvidenceVerificationStatus.MISSING_EVIDENCE

    # Test outdated/inactive policy version rejection against SQLite
    db_path = tmp_path / "ver.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    v1 = ingest_policy_document(
        b"1. Policy Rule\nEnforce annual security policy review.",
        file_name="sec_v1.txt",
        title="Security Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    ingest_policy_document(
        b"1. Policy Rule\nEnforce semi-annual security policy review.",
        file_name="sec_v2.txt",
        title="Security Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert v1.policy_id
    v1_chunk = get_chunks_for_policy(v1.policy_id, db_path=db_path)[0]
    retrieved_v1 = IndexedChunkRecord(
        chunk_id=v1_chunk.id,
        policy_id=v1.policy_id,
        policy_title="Security Policy",
        policy_version=1,
        source_type="Policy",
        is_active_version=False,
        chunk_text=v1_chunk.chunk_text,
        similarity_score=0.9,
    )

    rejected = verify_policy_evidence_item(
        SupportingEvidenceItem(
            policy_id=v1.policy_id,
            chunk_id=v1_chunk.id,
            relevant_quotation="Enforce annual security policy review.",
        ),
        retrieved_chunks_by_id={v1_chunk.id: retrieved_v1},
        db_path=db_path,
    )
    assert rejected.verification_status == EvidenceVerificationStatus.UNVERIFIED
    assert "inactive/superseded" in rejected.notes
