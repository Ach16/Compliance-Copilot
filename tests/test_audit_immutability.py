"""Stage 9 tests confirming review_events remains strictly append-only after migration 009."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import submit_finding_decision
from database.db import initialize_database, transaction
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import reviews as review_repo
from database.schemas import (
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
)
from utils.exceptions import DatabaseError


def test_review_events_triggers_and_repo_block_update_and_delete(tmp_path: Path) -> None:
    db_path = tmp_path / "audit_immutability.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Governance Circular",
            authority=Authority.RBI,
            file_name="rbi_gov.pdf",
            file_path="data/circulars/rbi_gov.pdf",
            file_hash="hash_audit_imm_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="1.2",
            page_number=1,
            clause_text="Board shall review compliance posture quarterly.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Conduct quarterly Board compliance review.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Board shall review compliance posture quarterly.",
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
            analysis_summary="Quarterly Board pack omitted IT controls.",
        ),
        db_path=db_path,
    )

    reviewer = ReviewerIdentity(
        reviewer_id="demo_compliance_officer",
        display_name="Demo Compliance Officer",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    result = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Confirmed with Board secretariat.",
        db_path=db_path,
    )
    event_id = result.review_event.id

    with pytest.raises(DatabaseError, match="append-only"):
        review_repo.update_review_event(event_id, comment="Tamper attempt")
    with pytest.raises(DatabaseError, match="append-only"):
        review_repo.delete_review_event(event_id)

    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(db_path) as conn:
            conn.execute(
                "UPDATE review_events SET decision = 'Reject' WHERE id = ?;",
                (event_id,),
            )

    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(db_path) as conn:
            conn.execute(
                "DELETE FROM review_events WHERE id = ?;",
                (event_id,),
            )

    events = review_repo.get_all_review_events(db_path=db_path)
    assert len(events) == 1
    assert events[0].id == event_id
    assert events[0].comment == "Confirmed with Board secretariat."
