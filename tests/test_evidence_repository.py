"""Stage 10 tests for remediation evidence repository queries, links, and optimistic concurrency."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.evidence_management import submit_evidence_file, verify_evidence_decision
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.schemas import (
    ActionCreate,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    RemediationEvidenceType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ReviewConflictError


def test_evidence_repository_queries_and_verification_concurrency(tmp_path: Path) -> None:
    db_path = tmp_path / "ev_repo.db"
    storage_dir = tmp_path / "ev_store"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI Logging Standard",
            authority=Authority.SEBI,
            file_name="sebi_log.pdf",
            file_path="data/circulars/sebi_log.pdf",
            file_hash="hash_ev_repo_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="4.1",
            page_number=1,
            clause_text="Retain access logs for 180 days.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Retain access logs for 180 days.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Retain access logs for 180 days.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.MEDIUM,
            severity_score=34,
            review_priority=2,
            analysis_summary="Retention configured to 30 days.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Update SIEM retention to 180 days.",
            verification_criteria="SIEM retention settings screenshot.",
        ),
        db_path=db_path,
    )
    reviewer = ReviewerIdentity(
        reviewer_id="officer_1",
        display_name="Officer 1",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Approved.",
        db_path=db_path,
    )

    ev = submit_evidence_file(
        action_id=action.id,
        evidence_type=RemediationEvidenceType.SYSTEM_SCREENSHOT,
        title="SIEM 180-day retention screenshot",
        description="Shows 180 day hot/warm policy.",
        original_filename="siem_180.png",
        file_bytes=b"\x89PNG\r\n\x1a\nfake_png_body",
        submitted_by="sec_engineer",
        storage_dir=storage_dir,
        db_path=db_path,
    )
    assert rem_evidence_repo.find_evidence_by_hash(ev.file_hash, db_path=db_path) is not None
    assert len(rem_evidence_repo.get_links_for_evidence(ev.id, db_path=db_path)) == 1

    upd_ev, _ = verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev.id,
            decision=RemediationEvidenceStatus.UNDER_REVIEW,
            reviewer_id=reviewer.reviewer_id,
            expected_evidence_version=1,
        ),
        reviewer=reviewer,
        expected_action_id=action.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    assert upd_ev.evidence_version == 2

    # Stale expected_evidence_version=1 must fail
    with pytest.raises(ReviewConflictError, match="Concurrent verification conflict"):
        verify_evidence_decision(
            EvidenceVerificationDecision(
                evidence_id=ev.id,
                decision=RemediationEvidenceStatus.ACCEPTED,
                reviewer_id=reviewer.reviewer_id,
                verification_notes="Accepting stale version.",
                expected_evidence_version=1,
            ),
            reviewer=reviewer,
            expected_action_id=action.id,
            storage_dir=storage_dir,
            db_path=db_path,
        )
