"""Tests for Stage 8 policy_amendment_drafts repository and FK/rollback safety."""

from __future__ import annotations

from pathlib import Path

import pytest

from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.schemas import (
    AmendmentGenerationStatus,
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
    PolicyCreate,
    PolicySourceType,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError


def test_multiple_amendments_history_and_fk_enforcement(tmp_path: Path) -> None:
    db_path = tmp_path / "am_repo.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI Guidelines",
            authority=Authority.SEBI,
            file_name="sebi.pdf",
            file_path="data/circulars/sebi.pdf",
            file_hash="hash-am-repo-1",
        ),
        db_path=db_path,
    )
    cl = clause_repo.insert_clause(
        ClauseCreate(document_id=doc.id, clause_number="5", clause_text="Maintain logs.", page_number=1),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=cl.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Maintain logs for 5 years.",
                    source_quote="Maintain logs.",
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
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.MEDIUM,
            severity_score=35,
        ),
        db_path=db_path,
    )
    pol = policy_repo.insert_policy(
        PolicyCreate(source="Log Policy", source_type=PolicySourceType.POLICY, text="Retain for 1 year."),
        db_path=db_path,
    )

    drafts = amendment_repo.insert_amendment_drafts_bulk(
        [
            PolicyAmendmentDraftCreate(
                finding_id=finding.id,
                target_policy_id=pol.id,
                amendment_title="Extend Log Retention to 5 Years",
                amendment_type=PolicyAmendmentType.MODIFY_EXISTING_CLAUSE,
                target_section="1",
                existing_wording="Retain for 1 year.",
                proposed_wording="Retain for 5 years.",
                amendment_rationale="Align retention duration.",
                evidence_references=[obl.id, pol.id],
                generation_status=AmendmentGenerationStatus.DRAFT,
            ),
            PolicyAmendmentDraftCreate(
                finding_id=finding.id,
                target_policy_id=pol.id,
                amendment_title="Clarify Archive Format",
                amendment_type=PolicyAmendmentType.ADD_CLAUSE,
                target_section="1.1",
                proposed_wording="Archived logs shall be tamper-evident.",
                amendment_rationale="Ensures integrity.",
                evidence_references=[obl.id],
                generation_status=AmendmentGenerationStatus.DRAFT,
            ),
        ],
        db_path=db_path,
    )
    assert len(drafts) == 2
    assert len(amendment_repo.get_amendments_by_document(doc.id, db_path=db_path)) == 2

    assert amendment_repo.mark_amendments_historical(finding.id, db_path=db_path) == 2
    assert amendment_repo.get_amendments_by_finding(finding.id, current_only=True, db_path=db_path) == []
    assert len(amendment_repo.get_amendments_by_finding(finding.id, current_only=False, db_path=db_path)) == 2

    with pytest.raises(DatabaseError):
        amendment_repo.insert_amendment_draft(
            PolicyAmendmentDraftCreate(
                finding_id=generate_uuid(),
                amendment_title="Orphan",
                amendment_type=PolicyAmendmentType.NEW_POLICY_SECTION,
                proposed_wording="Text",
                amendment_rationale="Rationale",
            ),
            db_path=db_path,
        )
