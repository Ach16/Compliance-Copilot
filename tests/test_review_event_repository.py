"""Stage 9 tests for append-only review_events repository queries and filtering."""

from __future__ import annotations

from pathlib import Path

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
    ReviewEntityType,
    ReviewerIdentity,
    SeverityLevel,
)


def test_review_event_queries_by_entity_finding_document_and_reviewer(tmp_path: Path) -> None:
    db_path = tmp_path / "review_events_repo.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Outsourcing Circular",
            authority=Authority.RBI,
            file_name="rbi_out.pdf",
            file_path="data/circulars/rbi_out.pdf",
            file_hash="hash_rev_repo_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="2.1",
            page_number=1,
            clause_text="Annual vendor audit is mandatory.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Conduct annual vendor security audit.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Annual vendor audit is mandatory.",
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
            severity_score=35,
            review_priority=2,
            analysis_summary="Vendor audit cadence missing.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Schedule annual vendor IT audit.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            amendment_title="Add Vendor Audit Clause",
            amendment_type=PolicyAmendmentType.ADD_CLAUSE,
            proposed_wording="Vendors shall be audited annually.",
            amendment_rationale="Regulatory compliance.",
        ),
        db_path=db_path,
    )

    r_one = ReviewerIdentity(
        reviewer_id="officer_one",
        display_name="Officer One",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    r_two = ReviewerIdentity(
        reviewer_id="officer_two",
        display_name="Officer Two",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )

    submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=r_one,
        comment="Finding confirmed.",
        db_path=db_path,
    )
    submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=r_two,
        comment="Action approved.",
        db_path=db_path,
    )
    submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.APPROVE,
        reviewer=r_two,
        comment="Draft approved.",
        db_path=db_path,
    )

    finding_history = review_repo.get_review_history_for_finding(finding.id, db_path=db_path)
    assert len(finding_history) == 3
    assert [e.entity_type for e in finding_history] == [
        ReviewEntityType.FINDING,
        ReviewEntityType.ACTION,
        ReviewEntityType.POLICY_AMENDMENT,
    ]
    assert all(e.is_demo_identity is True for e in finding_history)

    action_only = review_repo.get_review_history_for_entity(
        ReviewEntityType.ACTION, action.id, db_path=db_path
    )
    assert len(action_only) == 1
    assert action_only[0].entity_id == action.id

    by_reviewer = review_repo.get_review_events_filtered(
        reviewer_id="officer_two", db_path=db_path
    )
    assert len(by_reviewer) == 2

    by_doc = review_repo.get_review_events_by_document(doc.id, db_path=db_path)
    assert len(by_doc) == 3
