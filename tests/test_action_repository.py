"""Tests for Stage 8 actions SQLite repository, versioning, and approved-field protection."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from database.db import initialize_database, transaction
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    ActionCreate,
    ActionGenerationStatus,
    ActionStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    RemediationType,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError


def _seed_finding(db_path: Path) -> tuple[str, str]:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Guidelines",
            authority=Authority.RBI,
            file_name="rbi.pdf",
            file_path="data/circulars/rbi.pdf",
            file_hash="hash-act-repo-1",
        ),
        db_path=db_path,
    )
    cl = clause_repo.insert_clause(
        ClauseCreate(document_id=doc.id, clause_number="3.1", clause_text="Control requirement.", page_number=1),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=cl.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Control requirement.",
                    source_quote="Control requirement.",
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
            obligation_id=obl.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.HIGH,
            severity_score=50,
        ),
        db_path=db_path,
    )
    return doc.id, finding.id


def test_multiple_actions_versioning_and_approved_protection(tmp_path: Path) -> None:
    db_path = tmp_path / "act_repo.db"
    initialize_database(db_path=db_path)
    doc_id, fid = _seed_finding(db_path)

    inserted = action_repo.insert_actions_bulk(
        [
            ActionCreate(
                finding_id=fid,
                action_title="Draft Policy Update",
                action_description="Update internal policy wording.",
                action_reason="Missing policy rule.",
                remediation_type=RemediationType.POLICY_UPDATE,
                department="Compliance",
                owner_role="Compliance Officer",
                priority="HIGH",
                suggested_due_date="2027-03-31",
                due_date_basis="FIXED_REGULATORY_DEADLINE",
                verification_criteria="Approved policy PDF",
                generation_version="stage8_v1",
            ),
            ActionCreate(
                finding_id=fid,
                action_title="Implement Monitoring",
                action_description="Add automated quarterly monitoring check.",
                action_reason="Ensure ongoing adherence.",
                remediation_type=RemediationType.MONITORING,
                department="IT Risk",
                owner_role="Risk Manager",
                priority="NORMAL",
                verification_criteria="Quarterly report log",
                generation_version="stage8_v1",
            ),
        ],
        db_path=db_path,
    )
    assert len(inserted) == 2
    assert all(a.assigned_owner is None and a.approved_due_date is None for a in inserted)
    assert len(action_repo.get_actions_by_document(doc_id, db_path=db_path)) == 2

    # Simulate an officer-approved action on record 0; mark_actions_historical must preserve it!
    approved_id = inserted[0].id
    with transaction(db_path) as conn:
        conn.execute(
            "UPDATE actions SET action_status = 'Approved', approved_due_date = '2027-04-15' WHERE id = ?;",
            (approved_id,),
        )

    changed = action_repo.mark_actions_historical(fid, db_path=db_path)
    assert changed == 1  # Only unapproved draft record 1 became historical!
    still_approved = action_repo.get_action_by_id(approved_id, db_path=db_path)
    assert still_approved is not None
    assert still_approved.is_current is True
    assert still_approved.approved_due_date == "2027-04-15"


def test_action_fk_rollback_and_creation_guards(tmp_path: Path) -> None:
    db_path = tmp_path / "act_fk.db"
    initialize_database(db_path=db_path)
    _, fid = _seed_finding(db_path)

    with pytest.raises(PydanticValidationError, match="assigned_owner"):
        ActionCreate(
            finding_id=fid,
            action_description="Desc",
            assigned_owner="John Doe",
        )

    with pytest.raises(PydanticValidationError, match="auto-approved"):
        ActionCreate(
            finding_id=fid,
            action_description="Desc",
            action_status=ActionStatus.APPROVED,
        )

    with pytest.raises(DatabaseError):
        action_repo.insert_action(
            ActionCreate(
                finding_id=generate_uuid(),
                action_description="Orphan action must fail FK check.",
            ),
            db_path=db_path,
        )
