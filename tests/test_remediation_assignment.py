"""Stage 10 tests for role-based assignment, reassignment, and audit trail."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.remediation import assign_remediation_action
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import remediation_events as rem_event_repo
from database.schemas import (
    ActionCreate,
    ApplicabilityStatus,
    ApprovedActionData,
    AssignmentRequest,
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
from utils.exceptions import ValidationError


def test_role_based_assignment_and_audited_reassignment(tmp_path: Path) -> None:
    db_path = tmp_path / "rem_assign.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="IRDAI Outsourcing Guidelines",
            authority=Authority.IRDAI,
            file_name="irdai_out.pdf",
            file_path="data/circulars/irdai_out.pdf",
            file_hash="hash_rem_assign_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="3.1",
            page_number=1,
            clause_text="Vendor contracts shall include exit clauses.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Include exit clauses in vendor contracts.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Vendor contracts shall include exit clauses.",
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
            severity_score=32,
            review_priority=2,
            analysis_summary="Vendor template lacks exit clause.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Update standard vendor MSA exit clause.",
            department="Procurement",
            owner_role="Procurement Lead",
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
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        approved_action_data=ApprovedActionData(
            approved_department="Legal & Procurement",
            approved_owner_role="General Counsel",
        ),
        comment="Approved with Legal ownership.",
        db_path=db_path,
    )

    # Role-based initial assignment keeps assigned_owner=None (does NOT invent employees)
    assigned, ev1 = assign_remediation_action(
        AssignmentRequest(
            action_id=action.id,
            assignment_notes="Role-based assignment awaiting department head allocation.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert assigned.assigned_department == "Legal & Procurement"
    assert assigned.assigned_role == "General Counsel"
    assert assigned.assigned_owner is None
    assert assigned.assigned_display_name is None
    assert ev1.event_type == "ASSIGNMENT"

    # Reassignment without reason fails
    with pytest.raises(ValidationError, match="reassignment reason is required"):
        assign_remediation_action(
            AssignmentRequest(
                action_id=action.id,
                assigned_department="Vendor Risk",
                assigned_role="Head of Vendor Governance",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # Reassignment with reason records before/after snapshot cleanly
    reassigned, ev2 = assign_remediation_action(
        AssignmentRequest(
            action_id=action.id,
            assigned_department="Vendor Risk",
            assigned_role="Head of Vendor Governance",
            reason="Transferred from Legal to Vendor Governance team.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert reassigned.assigned_department == "Vendor Risk"
    assert reassigned.assigned_role == "Head of Vendor Governance"
    assert reassigned.assignment_version == 3
    assert ev2.event_type == "REASSIGNMENT"

    events = rem_event_repo.get_remediation_events_for_action(action.id, db_path=db_path)
    assert [e.event_type for e in events] == ["ASSIGNMENT", "REASSIGNMENT"]
    # AI original fields remain preserved
    assert reassigned.department == "Procurement"
    assert reassigned.owner_role == "Procurement Lead"
