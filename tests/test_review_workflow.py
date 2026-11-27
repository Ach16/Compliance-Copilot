"""Stage 9 end-to-end review workflow, dashboard metrics, and Streamlit AppTest smoke checks."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from config.settings import get_settings
from core.review_workflow import (
    get_demo_reviewer_identity,
    get_review_dashboard_summary,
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
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionCreate,
    ActionReviewState,
    AmendmentReviewState,
    ApplicabilityStatus,
    ApprovedActionData,
    ApprovedAmendmentData,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    DueDateType,
    EvidenceType,
    FindingCreate,
    FindingEvidenceCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentType,
    PolicyCreate,
    PolicySourceType,
    ReviewDecision,
    ReviewState,
    SeverityLevel,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_end_to_end_stage9_workflow_and_streamlit_review_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "e2e_stage9.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings(reload=True)
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI IT Governance Master Direction",
            authority=Authority.RBI,
            file_name="rbi_it_gov.pdf",
            file_path="data/circulars/rbi_it_gov.pdf",
            file_hash="hash_e2e_stage9_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="12.1",
            page_number=8,
            clause_text="REs shall conduct quarterly vulnerability assessment and penetration testing.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Conduct quarterly VAPT on critical applications.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="REs shall conduct quarterly vulnerability assessment and penetration testing.",
                    source_page_number=8,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                8,
            )
        ],
        db_path=db_path,
    )[0]
    policy = policy_repo.insert_policy(
        PolicyCreate(
            source="InfoSec Policy v3",
            source_type=PolicySourceType.POLICY,
            section="Section 6.2",
            title="Vulnerability Management Policy",
            text="Annual VAPT is conducted across internet-facing applications.",
        ),
        db_path=db_path,
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=45,
            review_priority=3,
            analysis_summary="Annual VAPT schedule fails quarterly requirement.",
            gap_description="Internal policy mandates annual rather than quarterly testing.",
            rationale="Frequency mismatch between annual policy and quarterly RBI mandate.",
            covered_components=["VAPT performed for internet-facing systems"],
            missing_requirements=["Quarterly cadence for critical applications"],
        ),
        db_path=db_path,
    )
    finding_repo.insert_finding_evidence(
        FindingEvidenceCreate(
            finding_id=finding.id,
            evidence_type=EvidenceType.INTERNAL_POLICY,
            source_id=policy.id,
            source_reference="Section 6.2",
            evidence_text="Annual VAPT is conducted across internet-facing applications.",
            evidence_source="InfoSec Policy v3",
            relevance_score=0.92,
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_title="Increase VAPT cadence to quarterly",
            action_description="Update VAPT testing schedule from annual to quarterly.",
            department="Information Security",
            owner_role="CISO",
            suggested_due_date="2027-07-31",
            verification_criteria="Quarterly VAPT reports signed off.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            target_policy_id=policy.id,
            amendment_title="Amend VAPT Cadence in InfoSec Policy",
            amendment_type=PolicyAmendmentType.MODIFY_EXISTING_CLAUSE,
            target_section="Section 6.2",
            existing_wording="Annual VAPT is conducted across internet-facing applications.",
            proposed_wording="Quarterly VAPT shall be conducted across all critical and internet-facing applications.",
            amendment_rationale="Aligns policy cadence with RBI Section 12.1.",
        ),
        db_path=db_path,
    )

    # Render Streamlit Review page BEFORE any human approval -> zero auto-approvals
    at = AppTest.from_file(str(PROJECT_ROOT / "app" / "pages" / "5_Review.py")).run(timeout=30)
    assert not at.exception

    f_before = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    a_before = action_repo.get_action_by_id(action.id, db_path=db_path)
    d_before = amendment_repo.get_amendment_by_id(amendment.id, db_path=db_path)
    assert f_before is not None and f_before.review_state == ReviewState.PENDING
    assert a_before is not None and a_before.review_state == ActionReviewState.PENDING_REVIEW
    assert d_before is not None and d_before.review_state == AmendmentReviewState.PENDING_REVIEW

    # Execute full human compliance review workflow via demo reviewer identity
    demo_reviewer = get_demo_reviewer_identity(reload_settings=True)
    assert demo_reviewer.is_demo_identity is True

    submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=demo_reviewer,
        comment="Gap verified against RBI Clause 12.1 and InfoSec Policy Section 6.2.",
        db_path=db_path,
    )
    submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=demo_reviewer,
        comment="Approved with Q3 target.",
        approved_action_data=ApprovedActionData(
            approved_action_description="Update VAPT schedule to quarterly for all critical systems.",
            approved_due_date="2027-07-15",
            approved_due_date_type=DueDateType.INTERNAL_TARGET,
        ),
        db_path=db_path,
    )
    submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.APPROVE,
        reviewer=demo_reviewer,
        comment="Approved wording for next policy committee cycle.",
        approved_amendment_data=ApprovedAmendmentData(
            approved_wording="Quarterly VAPT shall be conducted across all critical applications and internet-facing assets."
        ),
        db_path=db_path,
    )

    summary = get_review_dashboard_summary(db_path=db_path)
    assert summary.finding_counts[ReviewState.APPROVED.value] == 1
    assert summary.action_counts[ActionReviewState.APPROVED.value] == 1
    assert summary.amendment_counts[AmendmentReviewState.APPROVED.value] == 1
    assert summary.total_audit_events == 3
    assert len(review_repo.get_review_history_for_finding(finding.id, db_path=db_path)) == 3

    # Re-render Streamlit page after approvals -> still 0 exceptions
    at_after = AppTest.from_file(str(PROJECT_ROOT / "app" / "pages" / "5_Review.py")).run(
        timeout=30
    )
    assert not at_after.exception
    get_settings(reload=True)
