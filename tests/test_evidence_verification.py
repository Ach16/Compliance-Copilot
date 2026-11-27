"""Stage 10 tests for evidence verification, separation of duties, and non-auto-closure."""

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
    RemediationStatus,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


def test_evidence_verification_rules_and_separation_of_duties(tmp_path: Path) -> None:
    db_path = tmp_path / "ev_verify.db"
    storage_dir = tmp_path / "ev_store"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Access Control Circular",
            authority=Authority.RBI,
            file_name="rbi_acc.pdf",
            file_path="data/circulars/rbi_acc.pdf",
            file_hash="hash_ev_ver_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="3.3",
            page_number=2,
            clause_text="Review privileged roles monthly.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Review privileged roles monthly.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Review privileged roles monthly.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                2,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.HIGH,
            severity_score=44,
            review_priority=2,
            analysis_summary="Privileged access review quarterly.",
        ),
        db_path=db_path,
    )
    a1 = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Move privileged access review to monthly.",
            verification_criteria="Signed monthly IAM review export.",
        ),
        db_path=db_path,
    )
    a_other = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Separate unrelated action.",
            verification_criteria="Separate verification.",
        ),
        db_path=db_path,
    )

    reviewer = ReviewerIdentity(
        reviewer_id="compliance_verifier",
        display_name="Compliance Verifier",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    implementer_as_reviewer = ReviewerIdentity(
        reviewer_id="iam_admin",
        display_name="IAM Admin",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    for act in (a1, a_other):
        submit_action_decision(
            action_id=act.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="Approved.",
            db_path=db_path,
        )

    ev = submit_evidence_file(
        action_id=a1.id,
        evidence_type=RemediationEvidenceType.TRAINING_RECORD,
        title="Monthly IAM Review Export",
        description="Signed January and February monthly IAM review sheets.",
        original_filename="iam_review.csv",
        file_bytes=b"user,role,reviewed\nadmin,root,yes\n",
        submitted_by="iam_admin",
        storage_dir=storage_dir,
        db_path=db_path,
    )

    # Evidence linked to wrong action rejected
    with pytest.raises(ValidationError, match="not linked to corrective action"):
        verify_evidence_decision(
            EvidenceVerificationDecision(
                evidence_id=ev.id,
                decision=RemediationEvidenceStatus.ACCEPTED,
                reviewer_id=reviewer.reviewer_id,
                verification_notes="Wrong action check.",
            ),
            reviewer=reviewer,
            expected_action_id=a_other.id,
            storage_dir=storage_dir,
            db_path=db_path,
        )

    # Submitter cannot self-accept by default
    with pytest.raises(ValidationError, match="Separation of duties"):
        verify_evidence_decision(
            EvidenceVerificationDecision(
                evidence_id=ev.id,
                decision=RemediationEvidenceStatus.ACCEPTED,
                reviewer_id="iam_admin",
                verification_notes="Self-approving.",
            ),
            reviewer=implementer_as_reviewer,
            expected_action_id=a1.id,
            storage_dir=storage_dir,
            db_path=db_path,
        )

    # Missing reason on REJECTED / ADDITIONAL_EVIDENCE_REQUIRED fails
    with pytest.raises(ValidationError, match="reason/comment is required"):
        verify_evidence_decision(
            EvidenceVerificationDecision(
                evidence_id=ev.id,
                decision=RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
                reviewer_id=reviewer.reviewer_id,
                comment="  ",
            ),
            reviewer=reviewer,
            expected_action_id=a1.id,
            storage_dir=storage_dir,
            db_path=db_path,
        )

    # Request additional evidence, then accept
    ev_more, _ = verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev.id,
            decision=RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
            reviewer_id=reviewer.reviewer_id,
            comment="Need manager sign-off column included.",
        ),
        reviewer=reviewer,
        expected_action_id=a1.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    assert ev_more.evidence_status == RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED

    ev_acc, _ = verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Verified against monthly IAM review criteria.",
            expected_evidence_version=2,
        ),
        reviewer=reviewer,
        expected_action_id=a1.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    assert ev_acc.evidence_status == RemediationEvidenceStatus.ACCEPTED

    # Accepting evidence does NOT automatically close the action
    action_after = action_repo.get_action_by_id(a1.id, db_path=db_path)
    assert action_after is not None
    assert action_after.remediation_status != RemediationStatus.COMPLETED
