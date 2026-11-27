"""Tests for Stage 7 findings persistence, history tracking, and DB constraints."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    ReviewPriorityLevel,
    ReviewState,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError


def _seed_obligation(db_path: Path) -> tuple[str, str]:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI Cybersecurity Circular",
            authority=Authority.SEBI,
            file_name="sebi_cyber.pdf",
            file_path="data/circulars/sebi_cyber.pdf",
            file_hash="hash-find-repo-1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="2.1",
            clause_text="Conduct annual vulnerability assessment and penetration testing.",
            page_number=2,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Conduct annual VAPT.",
                    source_quote="Conduct annual vulnerability assessment and penetration testing.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                2,
            )
        ],
        db_path=db_path,
    )[0]
    return doc.id, obl.id


def test_finding_insertion_retrieval_and_historical_version_preservation(tmp_path: Path) -> None:
    db_path = tmp_path / "findings_repo.db"
    initialize_database(db_path=db_path)
    doc_id, obl_id = _seed_obligation(db_path)

    f_v1 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl_id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=40,
            review_priority=4,
            review_priority_level=ReviewPriorityLevel.HIGH,
            analysis_summary="Initial partial finding.",
            gap_description="Missing external VAPT sign-off.",
            covered_components=["Internal scan"],
            missing_requirements=["CERT-In empanelled VAPT"],
            analysis_version="stage7_v1",
            is_current=True,
        ),
        db_path=db_path,
    )
    assert f_v1.review_state == ReviewState.PENDING
    assert f_v1.covered_components == ["Internal scan"]

    # Mark v1 historical and insert updated v1 / v2 finding without losing history
    changed = finding_repo.mark_findings_historical(obl_id, db_path=db_path)
    assert changed == 1

    f_v2 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl_id,
            status=FindingStatus.COMPLIANT,
            severity=SeverityLevel.LOW,
            severity_score=0,
            review_priority=0,
            review_priority_level=ReviewPriorityLevel.LOW,
            analysis_summary="Updated finding after policy remediation.",
            covered_components=["Internal scan", "CERT-In empanelled VAPT"],
            analysis_version="stage7_v1",
            is_current=True,
        ),
        db_path=db_path,
    )

    current_only = finding_repo.get_findings_by_obligation(obl_id, current_only=True, db_path=db_path)
    all_history = finding_repo.get_findings_by_obligation(obl_id, current_only=False, db_path=db_path)
    doc_current = finding_repo.get_findings_by_document(doc_id, current_only=True, db_path=db_path)
    assert [f.id for f in current_only] == [f_v2.id]
    assert {f.id for f in all_history} == {f_v1.id, f_v2.id}
    assert [f.id for f in doc_current] == [f_v2.id]


def test_finding_fk_enforcement_unique_current_and_unapproved_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "findings_constraints.db"
    initialize_database(db_path=db_path)
    _, obl_id = _seed_obligation(db_path)

    with pytest.raises(ValidationError, match="approved"):
        FindingCreate(
            obligation_id=obl_id,
            status=FindingStatus.COMPLIANT,
            severity=SeverityLevel.LOW,
            review_state=ReviewState.APPROVED,
        )

    with pytest.raises(DatabaseError):
        finding_repo.insert_finding(
            FindingCreate(
                obligation_id=generate_uuid(),
                status=FindingStatus.MANUAL_CHECK,
                severity=SeverityLevel.MEDIUM,
                severity_score=25,
            ),
            db_path=db_path,
        )

    # Two current findings for the same (obligation_id, analysis_version) violate partial unique index
    finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl_id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=40,
            analysis_version="stage7_v1",
            is_current=True,
        ),
        db_path=db_path,
    )
    with pytest.raises(DatabaseError):
        finding_repo.insert_finding(
            FindingCreate(
                obligation_id=obl_id,
                status=FindingStatus.COMPLIANT,
                severity=SeverityLevel.LOW,
                severity_score=0,
                analysis_version="stage7_v1",
                is_current=True,
            ),
            db_path=db_path,
        )
