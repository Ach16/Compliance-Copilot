"""Stage 9 tests for corrective action editing, approval, and AI-draft preservation."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    ActionCreate,
    ActionGenerationStatus,
    ActionReviewState,
    ActionStatus,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    DueDateType,
    ExecutionStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
    ApprovedActionData,
)
from utils.exceptions import ValidationError


@pytest.fixture()
def reviewer() -> ReviewerIdentity:
    return ReviewerIdentity(
        reviewer_id="officer_vikram",
        display_name="Vikram Mehta (Demo)",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )


def _seed_action(
    tmp_path: Path,
    *,
    generation_status: ActionGenerationStatus = ActionGenerationStatus.DRAFT,
):
    db_path = tmp_path / "action_review.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="IRDAI Information Security Guidelines",
            authority=Authority.IRDAI,
            file_name="irdai_infosec.pdf",
            file_path="data/circulars/irdai_infosec.pdf",
            file_hash="hash_action_rev_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="8.4",
            page_number=10,
            clause_text="Insurers shall enforce MFA for all privileged administrative access.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Enforce MFA for privileged administrative access.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Insurers shall enforce MFA for all privileged administrative access.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                10,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=44,
            review_priority=2,
            analysis_summary="MFA missing on legacy bastion hosts.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_title="Enable MFA on legacy bastion hosts",
            action_description="AI Draft: Roll out hardware MFA for all privileged admin portals.",
            department="Information Security",
            owner_role="CISO",
            regulatory_deadline="2027-09-30",
            suggested_due_date="2027-09-15",
            due_date_basis="REGULATORY_DEADLINE_BUFFER",
            verification_criteria="IAM configuration screenshot and PAM audit log.",
            generation_status=generation_status,
        ),
        db_path=db_path,
    )
    return db_path, action


def test_edit_and_approve_action_preserves_original_ai_fields(tmp_path: Path, reviewer) -> None:
    db_path, action = _seed_action(tmp_path)

    # Step 1: Edit action while moving PENDING_REVIEW -> IN_REVIEW
    edit_res = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.EDIT,
        reviewer=reviewer,
        comment="Tightened scope to include jump servers and set approved due date.",
        approved_action_data=ApprovedActionData(
            approved_action_title="Enforce Hardware MFA Across Bastion and Jump Hosts",
            approved_action_description="Approved Draft: Enforce FIDO2 MFA across all admin bastions and jump hosts.",
            approved_department="Cybersecurity Operations",
            approved_owner_role="VP Infrastructure Security",
            approved_due_date="2027-08-31",
            approved_due_date_type=DueDateType.INTERNAL_TARGET,
            approved_verification_criteria="Signed CISO attestation + zero legacy password logins.",
        ),
        db_path=db_path,
    )
    assert edit_res.new_state == ActionReviewState.IN_REVIEW.value

    # Step 2: Approve edited action
    approve_res = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Approved for Q3 remediation backlog.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert approve_res.new_state == ActionReviewState.APPROVED.value

    updated = action_repo.get_action_by_id(action.id, db_path=db_path)
    assert updated is not None
    # Original AI fields remain untouched
    assert updated.action_title == "Enable MFA on legacy bastion hosts"
    assert updated.action_description == "AI Draft: Roll out hardware MFA for all privileged admin portals."
    assert updated.department == "Information Security"
    assert updated.owner_role == "CISO"
    assert updated.suggested_due_date == "2027-09-15"
    assert updated.verification_criteria == "IAM configuration screenshot and PAM audit log."
    # Separate approved values persisted cleanly
    assert updated.approved_action_title == "Enforce Hardware MFA Across Bastion and Jump Hosts"
    assert updated.approved_action_description == "Approved Draft: Enforce FIDO2 MFA across all admin bastions and jump hosts."
    assert updated.approved_department == "Cybersecurity Operations"
    assert updated.approved_owner_role == "VP Infrastructure Security"
    assert updated.approved_due_date == "2027-08-31"
    assert updated.approved_due_date_type == DueDateType.INTERNAL_TARGET
    assert updated.approved_verification_criteria == "Signed CISO attestation + zero legacy password logins."
    assert updated.action_status == ActionStatus.APPROVED
    assert updated.execution_status == ExecutionStatus.READY_FOR_EXECUTION
    assert updated.assigned_owner is None  # Stage 9 does not assign individual employees


def test_skipped_or_manual_actions_respect_approval_guards(tmp_path: Path, reviewer) -> None:
    db_skipped, skipped_action = _seed_action(
        tmp_path / "skipped", generation_status=ActionGenerationStatus.SKIPPED_COMPLIANT
    )
    with pytest.raises(ValidationError, match="Cannot approve action"):
        submit_action_decision(
            action_id=skipped_action.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            db_path=db_skipped,
        )

    db_manual, manual_action = _seed_action(
        tmp_path / "manual", generation_status=ActionGenerationStatus.MANUAL_REVIEW_REQUIRED
    )
    with pytest.raises(ValidationError, match="comment is required"):
        submit_action_decision(
            action_id=manual_action.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="",
            db_path=db_manual,
        )
