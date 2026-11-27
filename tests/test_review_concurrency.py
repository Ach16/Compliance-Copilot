"""Stage 9 optimistic concurrency control tests across Findings, Actions, and Amendments."""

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
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ReviewConflictError


def test_stale_review_version_rejected_for_finding_action_and_amendment(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrency.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Concurrent Review Test Circular",
            authority=Authority.RBI,
            file_name="rbi_conc.pdf",
            file_path="data/circulars/rbi_conc.pdf",
            file_hash="hash_conc_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="10.1",
            page_number=1,
            clause_text="Dual control shall apply to treasury wires.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Enforce dual control for treasury wires.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Dual control shall apply to treasury wires.",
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
            severity_score=40,
            review_priority=2,
            analysis_summary="Maker-checker missing.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Enable maker-checker workflow.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            amendment_title="Treasury Dual Control Clause",
            amendment_type=PolicyAmendmentType.ADD_CLAUSE,
            proposed_wording="All wires require maker and checker sign-off.",
            amendment_rationale="Aligns Treasury policy.",
        ),
        db_path=db_path,
    )

    reviewer_a = ReviewerIdentity(
        reviewer_id="officer_a",
        display_name="Officer A",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    reviewer_b = ReviewerIdentity(
        reviewer_id="officer_b",
        display_name="Officer B",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )

    # First reviewer moves each entity from v1 -> v2
    f_r1 = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer_a,
        expected_review_version=1,
        db_path=db_path,
    )
    assert f_r1.new_review_version == 2

    a_r1 = submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer_a,
        expected_review_version=1,
        db_path=db_path,
    )
    assert a_r1.new_review_version == 2

    d_r1 = submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer_a,
        expected_review_version=1,
        db_path=db_path,
    )
    assert d_r1.new_review_version == 2

    # Second reviewer using stale expected_review_version=1 fails with ReviewConflictError
    with pytest.raises(ReviewConflictError, match="Concurrent review conflict"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer_b,
            expected_review_version=1,
            db_path=db_path,
        )

    with pytest.raises(ReviewConflictError, match="Concurrent review conflict"):
        submit_action_decision(
            action_id=action.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer_b,
            expected_review_version=1,
            db_path=db_path,
        )

    with pytest.raises(ReviewConflictError, match="Concurrent review conflict"):
        submit_amendment_decision(
            amendment_id=amendment.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer_b,
            expected_review_version=1,
            db_path=db_path,
        )

    # Verify only the 3 non-conflicting audit events exist
    assert len(review_repo.get_all_review_events(db_path=db_path)) == 3

    # Reviewer B refreshes version=2 and succeeds cleanly -> v3
    f_r2 = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer_b,
        comment="Reviewed latest version.",
        expected_review_version=2,
        db_path=db_path,
    )
    assert f_r2.new_review_version == 3
