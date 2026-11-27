"""Stage 10 tests for deterministic progress validation and blocker preservation."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.remediation import update_remediation_progress
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import remediation as rem_repo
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
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


def test_progress_rules_100_percent_guard_and_blocker_history(tmp_path: Path) -> None:
    db_path = tmp_path / "rem_progress.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI KYC Update",
            authority=Authority.RBI,
            file_name="rbi_kyc.pdf",
            file_path="data/circulars/rbi_kyc.pdf",
            file_hash="hash_rem_prog_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="6.2",
            page_number=3,
            clause_text="Periodic KYC updation reminders shall be sent.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Send periodic KYC updation reminders.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Periodic KYC updation reminders shall be sent.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                3,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.MEDIUM,
            severity_score=30,
            review_priority=2,
            analysis_summary="SMS reminders missing.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Add automated SMS reminders for periodic KYC.",
            verification_criteria="SMS gateway logs.",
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

    # Entering 100% directly into IN_PROGRESS or setting COMPLETED directly is blocked
    with pytest.raises(ValidationError, match="between 1 and 99"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.IN_PROGRESS,
                progress_percentage=100,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    with pytest.raises(ValidationError, match="COMPLETED cannot be set via progress update"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.COMPLETED,
                progress_percentage=100,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # Start progress at 45%
    a1, _ = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=45,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert a1.progress_percentage == 45

    # Blocker requires description and reason and preserves 45%
    with pytest.raises(ValidationError, match="blocker_description and blocker_reason"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.BLOCKED,
                blocker_description="Waiting on vendor",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    a2, _ = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.BLOCKED,
            blocker_description="SMS DLT template approval delayed",
            blocker_reason="Telecom DLT registration pending",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert a2.progress_percentage == 45
    assert a2.blocker_summary == "SMS DLT template approval delayed"

    # Resolve blocker -> preserved in remediation_blockers table
    a3, _ = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=85,
            comment="DLT template approved by operator.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert a3.blocker_summary is None
    blockers = rem_repo.get_blockers_for_action(action.id, db_path=db_path)
    assert len(blockers) == 1
    assert blockers[0].is_resolved is True
    assert blockers[0].resolution_description == "DLT template approved by operator."

    # PENDING_EVIDENCE sets 100% implementation reported, NOT COMPLETED
    a4, _ = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.PENDING_EVIDENCE,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert a4.progress_percentage == 100
    assert a4.remediation_status == RemediationStatus.PENDING_EVIDENCE
