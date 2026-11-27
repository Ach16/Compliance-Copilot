"""Stage 9 tests for policy amendment draft review, editing, and policy immutability."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import submit_amendment_decision
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.schemas import (
    AmendmentReviewState,
    ApplicabilityStatus,
    ApprovedAmendmentData,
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
    PolicyCreate,
    PolicySourceType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


@pytest.fixture()
def reviewer() -> ReviewerIdentity:
    return ReviewerIdentity(
        reviewer_id="officer_priya",
        display_name="Priya Nair (Demo)",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )


def _seed_amendment(tmp_path: Path):
    db_path = tmp_path / "amendment_review.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="DPDP Rules Draft Circular",
            authority=Authority.MEITY,
            file_name="dpdp_notice.pdf",
            file_path="data/circulars/dpdp_notice.pdf",
            file_hash="hash_amd_rev_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="6.1",
            page_number=3,
            clause_text="Data Fiduciaries shall notify Data Principals within 72 hours of breach.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Notify Data Principals of personal data breach.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Data Fiduciaries shall notify Data Principals within 72 hours of breach.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                3,
            )
        ],
        db_path=db_path,
    )[0]
    policy = policy_repo.insert_policy(
        PolicyCreate(
            source="Privacy Policy v2.0",
            source_type=PolicySourceType.POLICY,
            section="Section 9",
            title="Incident Response Policy",
            text="Original Policy Text: Security incidents are escalated internally within 7 days.",
        ),
        db_path=db_path,
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.CRITICAL,
            severity_score=70,
            review_priority=4,
            analysis_summary="7-day internal notice violates 72-hour requirement.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            target_policy_id=policy.id,
            amendment_title="Update Breach Notification SLA",
            amendment_type=PolicyAmendmentType.MODIFY_EXISTING_CLAUSE,
            target_section="Section 9.1",
            existing_wording="Security incidents are escalated internally within 7 days.",
            proposed_wording="AI Proposed: Security breaches affecting personal data must be notified within 72 hours.",
            amendment_rationale="Closes regulatory timing gap.",
        ),
        db_path=db_path,
    )
    return db_path, policy, amendment


def test_edit_and_approve_amendment_never_modifies_source_policy_or_ai_draft(
    tmp_path: Path, reviewer
) -> None:
    db_path, policy, amendment = _seed_amendment(tmp_path)

    res1 = submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.EDIT,
        reviewer=reviewer,
        comment="Refined wording to include DPO sign-off.",
        approved_amendment_data=ApprovedAmendmentData(
            approved_amendment_title="Update Personal Data Breach Notification SLA (Section 9.1)",
            approved_target_section="Section 9.1(a)",
            approved_wording="Reviewer Approved: Data Principals and the Board shall be notified without delay and within 72 hours, signed off by DPO.",
        ),
        db_path=db_path,
    )
    assert res1.new_state == AmendmentReviewState.IN_REVIEW.value

    res2 = submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Approved for policy governance committee submission.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert res2.new_state == AmendmentReviewState.APPROVED.value

    reloaded_amd = amendment_repo.get_amendment_by_id(amendment.id, db_path=db_path)
    assert reloaded_amd is not None
    # Original AI proposal untouched
    assert reloaded_amd.amendment_title == "Update Breach Notification SLA"
    assert (
        reloaded_amd.proposed_wording
        == "AI Proposed: Security breaches affecting personal data must be notified within 72 hours."
    )
    assert reloaded_amd.existing_wording == "Security incidents are escalated internally within 7 days."
    # Approved wording stored separately
    assert (
        reloaded_amd.approved_wording
        == "Reviewer Approved: Data Principals and the Board shall be notified without delay and within 72 hours, signed off by DPO."
    )
    assert reloaded_amd.approved_target_section == "Section 9.1(a)"

    # Underlying internal policy table remains completely unchanged
    reloaded_policy = policy_repo.get_policy_by_id(policy.id, db_path=db_path)
    assert reloaded_policy is not None
    assert reloaded_policy.text == "Original Policy Text: Security incidents are escalated internally within 7 days."


def test_amendment_empty_wording_and_rejection_comment_enforced(
    tmp_path: Path, reviewer
) -> None:
    db_path, _, amendment = _seed_amendment(tmp_path)

    with pytest.raises(ValidationError, match="Approved policy wording cannot be empty"):
        submit_amendment_decision(
            amendment_id=amendment.id,
            decision=ReviewDecision.EDIT,
            reviewer=reviewer,
            approved_amendment_data=ApprovedAmendmentData(approved_wording="   "),
            db_path=db_path,
        )

    with pytest.raises(ValidationError, match="comment is required"):
        submit_amendment_decision(
            amendment_id=amendment.id,
            decision=ReviewDecision.REJECT,
            reviewer=reviewer,
            comment="",
            db_path=db_path,
        )
