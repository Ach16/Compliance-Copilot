"""Stage 10 tests for remediation_events immutability, atomic rollbacks, and concurrency."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.remediation import update_remediation_progress
from core.review_workflow import submit_action_decision
from database.db import initialize_database, transaction
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import remediation_events as rem_event_repo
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
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import DatabaseError, ReviewConflictError


def _seed_action(tmp_path: Path):
    db_path = tmp_path / "rem_events.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Audit Event Circular",
            authority=Authority.RBI,
            file_name="rbi_ev.pdf",
            file_path="data/circulars/rbi_ev.pdf",
            file_hash="hash_rem_ev_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="1.1",
            page_number=1,
            clause_text="Preserve remediation audit logs.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Preserve remediation audit logs.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Preserve remediation audit logs.",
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
            severity=SeverityLevel.MEDIUM,
            severity_score=30,
            review_priority=2,
            analysis_summary="Missing audit logs.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Configure immutable logging.",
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
    return db_path, action, reviewer


def test_remediation_events_append_only_and_stage9_untouched(tmp_path: Path) -> None:
    db_path, action, reviewer = _seed_action(tmp_path)

    _, ev = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=25,
            comment="Work started.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    with pytest.raises(DatabaseError, match="append-only"):
        rem_event_repo.update_remediation_event(ev.id, comment="Tamper")
    with pytest.raises(DatabaseError, match="append-only"):
        rem_event_repo.delete_remediation_event(ev.id)

    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(db_path) as conn:
            conn.execute(
                "UPDATE remediation_events SET comment = 'Tamper' WHERE id = ?;",
                (ev.id,),
            )

    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(db_path) as conn:
            conn.execute(
                "DELETE FROM remediation_events WHERE id = ?;",
                (ev.id,),
            )

    # Stage 9 review_events preserved separately
    assert len(review_repo.get_all_review_events(db_path=db_path)) == 1
    assert len(rem_event_repo.get_all_remediation_events(db_path=db_path)) >= 1


def test_rollback_and_stale_remediation_concurrency_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, action, reviewer = _seed_action(tmp_path)

    # Normal transition bumps remediation_version 1 -> 2
    a1, _ = update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=40,
            expected_remediation_version=1,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert a1.remediation_version == 2

    # Stale update using version 1 fails
    with pytest.raises(ReviewConflictError, match="Concurrent remediation conflict"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.PENDING_EVIDENCE,
                expected_remediation_version=1,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # Audit failure rolls back action update
    def _boom(*args, **kwargs):
        raise DatabaseError("Simulated audit write error")

    monkeypatch.setattr(rem_event_repo, "record_remediation_event_in_conn", _boom)
    with pytest.raises(DatabaseError, match="Simulated audit write error"):
        update_remediation_progress(
            RemediationUpdate(
                action_id=action.id,
                new_status=RemediationStatus.PENDING_EVIDENCE,
                expected_remediation_version=2,
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    unchanged = action_repo.get_action_by_id(action.id, db_path=db_path)
    assert unchanged is not None
    assert unchanged.remediation_status == RemediationStatus.IN_PROGRESS
    assert unchanged.remediation_version == 2
