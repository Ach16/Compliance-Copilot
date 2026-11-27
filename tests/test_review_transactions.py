"""Stage 9 atomic single-transaction rollback tests across finding, action, and amendment reviews."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import (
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
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionCreate,
    ActionReviewState,
    AmendmentReviewState,
    ApplicabilityStatus,
    ApprovedActionData,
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
    ReviewDecision,
    ReviewState,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import DatabaseError


def test_audit_insert_failure_rolls_back_all_entity_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "rollback_test.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Liquidity Guidelines",
            authority=Authority.RBI,
            file_name="rbi_liq.pdf",
            file_path="data/circulars/rbi_liq.pdf",
            file_hash="hash_tx_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="7.1",
            page_number=2,
            clause_text="LCR shall be reported daily.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Report LCR daily.",
                    obligation_type=ObligationType.REPORTING,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="LCR shall be reported daily.",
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
            severity_score=48,
            review_priority=3,
            analysis_summary="Daily LCR pipeline missing.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Build automated daily LCR reporting job.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            amendment_title="Update Treasury SOP",
            amendment_type=PolicyAmendmentType.ADD_CLAUSE,
            proposed_wording="Treasury shall submit LCR daily.",
            amendment_rationale="Aligns SOP with RBI Section 7.1.",
        ),
        db_path=db_path,
    )

    def _boom(*args, **kwargs):
        raise DatabaseError("Simulated audit write failure")

    monkeypatch.setattr(review_repo, "record_review_event_in_conn", _boom)

    reviewer = ReviewerIdentity(
        reviewer_id="demo_compliance_officer",
        display_name="Demo Compliance Officer",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )

    with pytest.raises(DatabaseError, match="Simulated audit write failure"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="Should roll back.",
            db_path=db_path,
        )
    f_after = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_after is not None
    assert f_after.review_state == ReviewState.PENDING
    assert f_after.review_version == 1
    assert f_after.reviewed_by is None

    with pytest.raises(DatabaseError, match="Simulated audit write failure"):
        submit_action_decision(
            action_id=action.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            approved_action_data=ApprovedActionData(
                approved_action_description="Edited action that must roll back."
            ),
            db_path=db_path,
        )
    a_after = action_repo.get_action_by_id(action.id, db_path=db_path)
    assert a_after is not None
    assert a_after.review_state == ActionReviewState.PENDING_REVIEW
    assert a_after.review_version == 1
    assert a_after.approved_action_description is None

    with pytest.raises(DatabaseError, match="Simulated audit write failure"):
        submit_amendment_decision(
            amendment_id=amendment.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            approved_amendment_data=ApprovedAmendmentData(
                approved_wording="Edited wording that must roll back."
            ),
            db_path=db_path,
        )
    d_after = amendment_repo.get_amendment_by_id(amendment.id, db_path=db_path)
    assert d_after is not None
    assert d_after.review_state == AmendmentReviewState.PENDING_REVIEW
    assert d_after.review_version == 1
    assert d_after.approved_wording is None

    assert review_repo.get_all_review_events(db_path=db_path) == []
