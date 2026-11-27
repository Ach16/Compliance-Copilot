"""Stage 10 tests for explicit remediation status transition validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.evidence_management import submit_evidence_file, verify_evidence_decision
from core.remediation import close_remediation_action, update_remediation_progress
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
    ClosureDecision,
    ClosureOutcome,
    DocumentCreate,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    FindingCreate,
    FindingRemediationStatus,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    RemediationEvidenceType,
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


def _setup_approved_action(tmp_path: Path):
    db_path = tmp_path / "rem_transitions.db"
    storage_dir = tmp_path / "ev_store"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI BCP Circular",
            authority=Authority.SEBI,
            file_name="sebi_bcp.pdf",
            file_path="data/circulars/sebi_bcp.pdf",
            file_hash="hash_rem_tr_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="4.3",
            page_number=2,
            clause_text="Conduct DR drills semi-annually.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Conduct semi-annual DR drills.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Conduct DR drills semi-annually.",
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
            analysis_summary="Annual DR drill insufficient.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Schedule and execute semi-annual DR drill.",
            verification_criteria="DR drill sign-off report.",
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
    return db_path, storage_dir, finding, action, reviewer


def test_full_valid_lifecycle_and_invalid_transitions(tmp_path: Path) -> None:
    db_path, storage_dir, finding, action, reviewer = _setup_approved_action(tmp_path)

    # Cannot jump directly NOT_STARTED -> PENDING_EVIDENCE or COMPLETED
    with pytest.raises(ValidationError, match="Invalid remediation transition"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.PENDING_EVIDENCE,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # NOT_STARTED -> IN_PROGRESS -> BLOCKED -> IN_PROGRESS -> PENDING_EVIDENCE
    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=30,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.BLOCKED,
            blocker_description="DR failover circuit pending vendor provisioning",
            blocker_reason="Telecom circuit delay",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    a_blocked = action_repo.get_action_by_id(action.id, db_path=db_path)
    assert a_blocked is not None and a_blocked.progress_percentage == 30

    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=65,
            comment="Telecom circuit activated and tested.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.PENDING_EVIDENCE,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    # Cannot transition to EVIDENCE_SUBMITTED without uploaded evidence
    with pytest.raises(ValidationError, match="without at least one submitted evidence file"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.EVIDENCE_SUBMITTED,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    ev = submit_evidence_file(
        action_id=action.id,
        evidence_type=RemediationEvidenceType.AUDIT_REPORT,
        title="DR Drill Sign-off Report",
        description="Signed semi-annual failover test results.",
        original_filename="dr_report.pdf",
        file_bytes=b"%PDF-1.4 drill report content",
        submitted_by="infra_lead",
        storage_dir=storage_dir,
        db_path=db_path,
    )

    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.EVIDENCE_SUBMITTED,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.VERIFICATION_IN_PROGRESS,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Matches DR drill verification criteria.",
        ),
        reviewer=reviewer,
        expected_action_id=action.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    close_remediation_action(
        ClosureDecision(
            action_id=action.id,
            decision=ClosureOutcome.CLOSED_VERIFIED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="All DR verification criteria met.",
            accepted_evidence_ids=[ev.id],
            actual_completion_date="2027-06-20",
            closure_comment="Verified and closed.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    # Terminal COMPLETED blocks progress transitions unless reopened
    with pytest.raises(ValidationError, match="Invalid remediation transition"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.IN_PROGRESS,
                progress_percentage=50,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )


def test_cancelled_action_does_not_mark_finding_completed(tmp_path: Path) -> None:
    db_path, _, finding, action, reviewer = _setup_approved_action(tmp_path)

    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.CANCELLED,
            comment="Superseded by new architecture retirement.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    f_after = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_after is not None
    assert f_after.remediation_status == FindingRemediationStatus.CANCELLED
    assert f_after.remediation_status != FindingRemediationStatus.REMEDIATION_COMPLETED
