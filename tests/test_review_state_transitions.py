"""Stage 9 tests for review workflow state transitions and role validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import (
    ensure_reviewer_authorized,
    mark_finding_reanalysis_completed,
    start_finding_review,
    submit_action_decision,
    submit_amendment_decision,
    submit_finding_decision,
)
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policy_amendments as amendment_repo
from database.schemas import (
    ActionCreate,
    ActionReviewState,
    AmendmentReviewState,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentType,
    ReviewDecision,
    ReviewState,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


@pytest.fixture()
def reviewer() -> ReviewerIdentity:
    return ReviewerIdentity(
        reviewer_id="demo_compliance_officer",
        display_name="Demo Compliance Officer",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )


@pytest.fixture()
def seeded_db(tmp_path: Path):
    db_path = tmp_path / "stage9_transitions.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Digital Lending Guidelines",
            authority=Authority.RBI,
            file_name="rbi_dl.pdf",
            file_path="data/circulars/rbi_dl.pdf",
            file_hash="hash_stage9_trans_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="5.1",
            page_number=2,
            clause_text="REs shall disclose Key Fact Statement before loan execution.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Disclose Key Fact Statement before loan execution.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="REs shall disclose Key Fact Statement before loan execution.",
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
            severity_score=45,
            review_priority=2,
            analysis_summary="KFS workflow missing pre-execution check.",
            citation_status=CitationStatus.EXACT_MATCH.value,
            evidence_status="VERIFIED",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_title="Add KFS pre-execution gate",
            action_description="Implement mandatory KFS acknowledgment prior to disbursement.",
            department="Lending Operations",
            owner_role="Head of Digital Lending",
            suggested_due_date="2027-06-30",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            amendment_title="Insert KFS Pre-Execution Clause",
            amendment_type=PolicyAmendmentType.ADD_CLAUSE,
            target_section="Section 4.2",
            existing_wording="Loan terms are shared after sanction.",
            proposed_wording="Loan terms and Key Fact Statement shall be disclosed prior to execution.",
            amendment_rationale="Aligns credit policy with RBI Section 5.1.",
        ),
        db_path=db_path,
    )
    return db_path, finding, action, amendment


def test_viewer_role_cannot_submit_decisions(seeded_db) -> None:
    db_path, finding, _, _ = seeded_db
    viewer = ReviewerIdentity(
        reviewer_id="audit_observer",
        display_name="Read Only Observer",
        role="VIEWER",
        is_demo_identity=True,
    )
    with pytest.raises(ValidationError, match="not authorized"):
        ensure_reviewer_authorized(viewer)

    with pytest.raises(ValidationError, match="not authorized"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=viewer,
            db_path=db_path,
        )


def test_finding_valid_and_invalid_state_transitions(seeded_db, reviewer) -> None:
    db_path, finding, _, _ = seeded_db

    # Pending -> In Review -> Requires Re-analysis -> Pending -> Approved
    r1 = start_finding_review(finding.id, reviewer=reviewer, db_path=db_path)
    assert r1.previous_state == ReviewState.PENDING.value
    assert r1.new_state == ReviewState.IN_REVIEW.value
    assert r1.new_review_version == 2

    r2 = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.REQUEST_REANALYSIS,
        reviewer=reviewer,
        comment="Need updated policy mapping coverage check.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert r2.new_state == ReviewState.REQUIRES_REANALYSIS.value

    # Invalid transition from REQUIRES_REANALYSIS -> APPROVE directly
    with pytest.raises(ValidationError, match="Invalid finding review transition"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            db_path=db_path,
        )

    r3 = mark_finding_reanalysis_completed(
        finding.id, reviewer=reviewer, expected_review_version=3, db_path=db_path
    )
    assert r3.new_state == ReviewState.PENDING.value

    r4 = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Verified after reanalysis.",
        expected_review_version=4,
        db_path=db_path,
    )
    assert r4.new_state == ReviewState.APPROVED.value

    # Terminal state APPROVED blocks further decisions
    with pytest.raises(ValidationError, match="Invalid finding review transition"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.REJECT,
            reviewer=reviewer,
            comment="Late reject attempt.",
            db_path=db_path,
        )


def test_action_valid_and_invalid_state_transitions(seeded_db, reviewer) -> None:
    db_path, _, action, _ = seeded_db

    r1 = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer,
        db_path=db_path,
    )
    assert r1.previous_state == ActionReviewState.PENDING_REVIEW.value
    assert r1.new_state == ActionReviewState.IN_REVIEW.value

    r2 = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.REQUEST_REVISION,
        reviewer=reviewer,
        comment="Specify verification sign-off criteria.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert r2.new_state == ActionReviewState.REVISION_REQUESTED.value

    # Cannot request revision again while already REVISION_REQUESTED
    with pytest.raises(ValidationError, match="Invalid corrective action transition"):
        submit_action_decision(
            action_id=action.id,
            decision=ReviewDecision.REQUEST_REVISION,
            reviewer=reviewer,
            comment="Duplicate request.",
            db_path=db_path,
        )

    r3 = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.REJECT,
        reviewer=reviewer,
        comment="Replaced by automated disbursement hold.",
        expected_review_version=3,
        db_path=db_path,
    )
    assert r3.new_state == ActionReviewState.REJECTED.value

    with pytest.raises(ValidationError, match="Invalid corrective action transition"):
        submit_action_decision(
            action_id=action.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            db_path=db_path,
        )


def test_amendment_valid_and_invalid_state_transitions(seeded_db, reviewer) -> None:
    db_path, _, _, amendment = seeded_db

    r1 = submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer,
        db_path=db_path,
    )
    assert r1.previous_state == AmendmentReviewState.PENDING_REVIEW.value
    assert r1.new_state == AmendmentReviewState.IN_REVIEW.value

    r2 = submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Wording aligns with RBI circular.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert r2.new_state == AmendmentReviewState.APPROVED.value

    with pytest.raises(ValidationError, match="Invalid policy amendment transition"):
        submit_amendment_decision(
            amendment_id=amendment.id,
            decision=ReviewDecision.EDIT,
            reviewer=reviewer,
            db_path=db_path,
        )
