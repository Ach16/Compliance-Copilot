"""Stage 9 tests for compliance finding review, comment rules, and limitation acknowledgment."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.review_workflow import get_finding_limitation_reasons, submit_finding_decision
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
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
    ReviewState,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


@pytest.fixture()
def reviewer() -> ReviewerIdentity:
    return ReviewerIdentity(
        reviewer_id="officer_ananya",
        display_name="Ananya Rao (Demo)",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )


def _create_finding(
    tmp_path: Path,
    *,
    citation_status: CitationStatus = CitationStatus.EXACT_MATCH,
    finding_status: FindingStatus = FindingStatus.NON_COMPLIANT,
    evidence_status: str = "VERIFIED",
    ambiguity_flag: bool = False,
    is_current: bool = True,
):
    db_path = tmp_path / "finding_review.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI Cyber Resilience Circular",
            authority=Authority.SEBI,
            file_name="sebi_cyber.pdf",
            file_path="data/circulars/sebi_cyber.pdf",
            file_hash="hash_finding_rev_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="3.2",
            page_number=4,
            clause_text="Market infrastructure institutions shall maintain offline immutable backups.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Maintain offline immutable backups.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Market infrastructure institutions shall maintain offline immutable backups.",
                ),
                citation_status,
                1.0 if citation_status == CitationStatus.EXACT_MATCH else 0.4,
                4,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=finding_status,
            severity=SeverityLevel.HIGH,
            severity_score=42,
            review_priority=3,
            analysis_summary="Offline immutable backup gap.",
            citation_status=citation_status.value,
            evidence_status=evidence_status,
            ambiguity_flag=ambiguity_flag,
            is_current=is_current,
        ),
        db_path=db_path,
    )
    return db_path, finding


def test_reject_and_reanalysis_require_non_empty_comment(tmp_path: Path, reviewer) -> None:
    db_path, finding = _create_finding(tmp_path)

    with pytest.raises(ValidationError, match="comment is required"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.REJECT,
            reviewer=reviewer,
            comment="   ",
            db_path=db_path,
        )

    with pytest.raises(ValidationError, match="comment is required"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.REQUEST_REANALYSIS,
            reviewer=reviewer,
            comment=None,
            db_path=db_path,
        )

    res = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.REJECT,
        reviewer=reviewer,
        comment="Control CR-14 already enforces air-gapped tape backups.",
        db_path=db_path,
    )
    assert res.new_state == ReviewState.REJECTED.value
    reloaded = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert reloaded is not None
    assert reloaded.reviewed_by == reviewer.reviewer_id
    assert reloaded.review_comment == "Control CR-14 already enforces air-gapped tape backups."


def test_unverified_citation_or_manual_finding_requires_ack_and_comment(
    tmp_path: Path, reviewer
) -> None:
    db_path, finding = _create_finding(
        tmp_path,
        citation_status=CitationStatus.UNVERIFIED,
        finding_status=FindingStatus.MANUAL_CHECK,
        evidence_status="INSUFFICIENT_EVIDENCE",
        ambiguity_flag=True,
    )
    reasons = get_finding_limitation_reasons(finding, db_path=db_path)
    assert len(reasons) >= 3

    # Missing acknowledgment -> blocked
    with pytest.raises(ValidationError, match="Explicit limitation acknowledgment"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="Approving anyway.",
            acknowledge_limitations=False,
            db_path=db_path,
        )

    # Acknowledged without comment -> blocked
    with pytest.raises(ValidationError, match="comment is required"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="",
            acknowledge_limitations=True,
            db_path=db_path,
        )

    # Acknowledged with rationale -> succeeds cleanly
    res = submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Manually cross-checked against original SEBI PDF page 4.",
        acknowledge_limitations=True,
        db_path=db_path,
    )
    assert res.new_state == ReviewState.APPROVED.value
    updated = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert updated is not None
    assert updated.acknowledged_limitations is True


def test_historical_finding_cannot_be_reviewed(tmp_path: Path, reviewer) -> None:
    db_path, finding = _create_finding(tmp_path, is_current=False)
    with pytest.raises(ValidationError, match="Historical finding versions"):
        submit_finding_decision(
            finding_id=finding.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            db_path=db_path,
        )
