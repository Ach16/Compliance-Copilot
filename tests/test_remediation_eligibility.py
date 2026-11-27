"""Stage 10 tests for remediation eligibility rules."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.remediation import (
    ensure_action_remediation_eligible,
    get_eligible_remediation_actions,
)
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    ActionCreate,
    ActionReviewState,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError, ValidationError


def test_only_approved_current_actions_enter_remediation(tmp_path: Path) -> None:
    db_path = tmp_path / "rem_elig.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Audit Circular",
            authority=Authority.RBI,
            file_name="rbi_audit.pdf",
            file_path="data/circulars/rbi_audit.pdf",
            file_hash="hash_rem_elig_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="2.1",
            page_number=1,
            clause_text="Audit logs shall be immutable.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Maintain immutable audit logs.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Audit logs shall be immutable.",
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
            severity=SeverityLevel.HIGH,
            severity_score=45,
            review_priority=2,
            analysis_summary="Mutable log storage detected.",
        ),
        db_path=db_path,
    )

    a_pending = action_repo.insert_action(
        ActionCreate(finding_id=finding.id, action_description="Pending action."),
        db_path=db_path,
    )
    a_in_rev = action_repo.insert_action(
        ActionCreate(finding_id=finding.id, action_description="In review action."),
        db_path=db_path,
    )
    a_rejected = action_repo.insert_action(
        ActionCreate(finding_id=finding.id, action_description="Rejected action."),
        db_path=db_path,
    )
    a_rev_req = action_repo.insert_action(
        ActionCreate(finding_id=finding.id, action_description="Revision requested action."),
        db_path=db_path,
    )
    a_approved = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Approved SIEM WORM action.",
            verification_criteria="WORM bucket policy verified.",
        ),
        db_path=db_path,
    )

    reviewer = ReviewerIdentity(
        reviewer_id="demo_compliance_officer",
        display_name="Demo Officer",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    submit_action_decision(
        action_id=a_in_rev.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer,
        db_path=db_path,
    )
    submit_action_decision(
        action_id=a_rejected.id,
        decision=ReviewDecision.REJECT,
        reviewer=reviewer,
        comment="Not needed.",
        db_path=db_path,
    )
    submit_action_decision(
        action_id=a_rev_req.id,
        decision=ReviewDecision.REQUEST_REVISION,
        reviewer=reviewer,
        comment="Clarify retention period.",
        db_path=db_path,
    )
    submit_action_decision(
        action_id=a_approved.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Approved for implementation.",
        db_path=db_path,
    )

    eligible = get_eligible_remediation_actions(db_path=db_path)
    assert [a.id for a in eligible] == [a_approved.id]

    for ineligible in (a_pending, a_in_rev, a_rejected, a_rev_req):
        with pytest.raises(ValidationError, match="not eligible for remediation"):
            ensure_action_remediation_eligible(ineligible.id, db_path=db_path)

    with pytest.raises(DatabaseError, match="was not found"):
        ensure_action_remediation_eligible(generate_uuid(), db_path=db_path)

    loaded_act, loaded_finding = ensure_action_remediation_eligible(a_approved.id, db_path=db_path)
    assert loaded_act.review_state == ActionReviewState.APPROVED
    assert loaded_finding.id == finding.id
