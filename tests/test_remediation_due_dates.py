"""Stage 10 tests for deterministic due-date, overdue, and deadline-change rules."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from core.remediation import evaluate_due_date_status, update_remediation_due_date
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
    ApprovedActionData,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    DueDateType,
    DueDateUpdateRequest,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


def test_due_date_evaluation_preserves_regulatory_and_approved_dates(tmp_path: Path) -> None:
    db_path = tmp_path / "rem_dates.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Timeline Circular",
            authority=Authority.RBI,
            file_name="rbi_time.pdf",
            file_path="data/circulars/rbi_time.pdf",
            file_hash="hash_rem_date_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="5.4",
            page_number=2,
            clause_text="Banks shall migrate by 2027-06-30.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Migrate controls by regulatory deadline.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Banks shall migrate by 2027-06-30.",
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
            severity_score=46,
            review_priority=2,
            analysis_summary="Migration pending.",
        ),
        db_path=db_path,
    )
    action_with_date = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Complete system migration.",
            regulatory_deadline="2027-06-30",
            suggested_due_date="2027-06-15",
        ),
        db_path=db_path,
    )
    action_no_date = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Action without explicit target date.",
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
        action_id=action_with_date.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        approved_action_data=ApprovedActionData(
            approved_due_date="2027-05-31",
            approved_due_date_type=DueDateType.INTERNAL_TARGET,
        ),
        db_path=db_path,
    )
    submit_action_decision(
        action_id=action_no_date.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        db_path=db_path,
    )

    loaded_with = action_repo.get_action_by_id(action_with_date.id, db_path=db_path)
    loaded_none = action_repo.get_action_by_id(action_no_date.id, db_path=db_path)
    assert loaded_with is not None and loaded_none is not None

    # Missing due date is never marked overdue
    none_eval = evaluate_due_date_status(loaded_none, reference_date=date(2028, 1, 1))
    assert none_eval.is_overdue is False
    assert none_eval.effective_due_date is None

    # Internal target 2027-05-31 passed on 2027-06-10, while regulatory deadline 2027-06-30 has NOT passed
    mid_eval = evaluate_due_date_status(loaded_with, reference_date=date(2027, 6, 10))
    assert mid_eval.is_overdue is True
    assert mid_eval.is_regulatory_overdue is False

    # Updating remediation due date requires reason and preserves regulatory & approved dates
    with pytest.raises(ValidationError, match="reason is required"):
        update_remediation_due_date(
            DueDateUpdateRequest(
                action_id=loaded_with.id,
                new_due_date="2027-06-20",
                reason="  ",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    updated, ev = update_remediation_due_date(
        DueDateUpdateRequest(
            action_id=loaded_with.id,
            new_due_date="2027-06-20",
            reason="Extended internal milestone within regulatory deadline buffer.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert updated.remediation_due_date == "2027-06-20"
    assert updated.approved_due_date == "2027-05-31"
    assert updated.suggested_due_date == "2027-06-15"
    assert updated.regulatory_deadline == "2027-06-30"
    assert ev.event_type == "DUE_DATE_CHANGED"
