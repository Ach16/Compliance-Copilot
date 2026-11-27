"""Stage 10 end-to-end remediation pipeline, policy amendment linkage, and Streamlit AppTest."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from config.settings import get_settings
from core.evidence_management import submit_evidence_file, verify_evidence_decision
from core.remediation import (
    assign_remediation_action,
    attach_and_verify_policy_amendment,
    close_remediation_action,
    get_remediation_dashboard_metrics,
    update_remediation_progress,
)
from core.review_workflow import (
    get_demo_reviewer_identity,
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
from database.schemas import (
    ActionCreate,
    ApplicabilityStatus,
    ApprovedActionData,
    AssignmentRequest,
    Authority,
    CitationStatus,
    ClauseCreate,
    ClosureDecision,
    ClosureOutcome,
    DocumentCreate,
    DueDateType,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    FindingCreate,
    FindingRemediationStatus,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentType,
    PolicyCreate,
    PolicySourceType,
    RemediationEvidenceType,
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    SeverityLevel,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_end_to_end_remediation_amendment_linkage_and_streamlit_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "e2e_stage10.db"
    ev_dir = tmp_path / "remediation_evidence"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("REMEDIATION_EVIDENCE_DIRECTORY", str(ev_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings(reload=True)
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Data Retention Circular",
            authority=Authority.RBI,
            file_name="rbi_ret.pdf",
            file_path="data/circulars/rbi_ret.pdf",
            file_hash="hash_e2e_s10_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="14.2",
            page_number=6,
            clause_text="Retain transaction records for 10 years.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Retain transaction records for 10 years.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Retain transaction records for 10 years.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                6,
            )
        ],
        db_path=db_path,
    )[0]
    policy_v1 = policy_repo.insert_policy(
        PolicyCreate(
            source="Data Retention Policy",
            source_type=PolicySourceType.POLICY,
            section="Section 3",
            title="Transaction Archive Policy",
            version_number=1,
            is_active_version=True,
            text="Original Policy v1: Retain transaction records for 5 years.",
        ),
        db_path=db_path,
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.HIGH,
            severity_score=48,
            review_priority=3,
            analysis_summary="5-year retention policy violates 10-year RBI rule.",
        ),
        db_path=db_path,
    )
    action = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_title="Update retention policy and archive storage",
            action_description="Increase transaction archive retention from 5 to 10 years.",
            department="Compliance Operations",
            owner_role="Chief Data Officer",
            suggested_due_date="2027-08-31",
            verification_criteria="Approved policy v2 and archive lifecycle rule export.",
        ),
        db_path=db_path,
    )
    amendment = amendment_repo.insert_amendment_draft(
        PolicyAmendmentDraftCreate(
            finding_id=finding.id,
            action_id=action.id,
            target_policy_id=policy_v1.id,
            amendment_title="Extend Archive Retention to 10 Years",
            amendment_type=PolicyAmendmentType.MODIFY_EXISTING_CLAUSE,
            target_section="Section 3",
            existing_wording="Retain transaction records for 5 years.",
            proposed_wording="Retain transaction records for at least 10 years.",
            amendment_rationale="Aligns with RBI Section 14.2.",
        ),
        db_path=db_path,
    )

    reviewer = get_demo_reviewer_identity(reload_settings=True)
    submit_finding_decision(
        finding_id=finding.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Finding confirmed.",
        db_path=db_path,
    )
    submit_action_decision(
        action_id=action.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        approved_action_data=ApprovedActionData(
            approved_due_date="2027-08-15",
            approved_due_date_type=DueDateType.INTERNAL_TARGET,
        ),
        comment="Approved action.",
        db_path=db_path,
    )
    submit_amendment_decision(
        amendment_id=amendment.id,
        decision=ReviewDecision.APPROVE,
        reviewer=reviewer,
        comment="Approved amendment.",
        db_path=db_path,
    )

    # Render Streamlit page BEFORE remediation updates -> zero exceptions & zero auto-closure
    at_before = AppTest.from_file(
        str(PROJECT_ROOT / "app" / "pages" / "9_Remediation_Tracking.py")
    ).run(timeout=30)
    assert not at_before.exception

    # Assign, progress, upload updated policy v2 & evidence, verify amendment + evidence, close
    assign_remediation_action(
        AssignmentRequest(action_id=action.id, assignment_notes="Assigned to CDO function."),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(
            action_id=action.id,
            new_status=RemediationStatus.IN_PROGRESS,
            progress_percentage=60,
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    policy_v2 = policy_repo.insert_policy(
        PolicyCreate(
            source="Data Retention Policy",
            source_type=PolicySourceType.POLICY,
            section="Section 3",
            title="Transaction Archive Policy",
            version_number=2,
            is_active_version=False,
            file_hash="sha256_policy_v2_hash",
            text="Updated Policy v2: Retain transaction records for at least 10 years.",
        ),
        db_path=db_path,
    )
    attach_and_verify_policy_amendment(
        action_id=action.id,
        amendment_id=amendment.id,
        updated_policy_document_id=policy_v2.id,
        verified=True,
        verification_notes="Verified 10-year wording matches Stage 9 approved amendment.",
        reviewer=reviewer,
        db_path=db_path,
    )

    update_remediation_progress(
        RemediationUpdate(action_id=action.id, new_status=RemediationStatus.PENDING_EVIDENCE),
        reviewer=reviewer,
        db_path=db_path,
    )
    ev = submit_evidence_file(
        action_id=action.id,
        evidence_type=RemediationEvidenceType.POLICY_DOCUMENT,
        title="Signed Archive Policy v2 & Lifecycle Export",
        description="Updated policy document + storage retention rule.",
        original_filename="archive_policy_v2.pdf",
        file_bytes=b"%PDF-1.4 archive policy v2 evidence",
        submitted_by="cdo_team",
        linked_amendment_id=amendment.id,
        linked_policy_id=policy_v2.id,
        storage_dir=ev_dir,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=action.id, new_status=RemediationStatus.EVIDENCE_SUBMITTED),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=action.id, new_status=RemediationStatus.VERIFICATION_IN_PROGRESS),
        reviewer=reviewer,
        db_path=db_path,
    )
    verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Matches verification criteria.",
        ),
        reviewer=reviewer,
        expected_action_id=action.id,
        storage_dir=ev_dir,
        db_path=db_path,
    )
    closed_act, _ = close_remediation_action(
        ClosureDecision(
            action_id=action.id,
            decision=ClosureOutcome.CLOSED_VERIFIED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="Policy v2 and lifecycle rule verified.",
            accepted_evidence_ids=[ev.id],
            actual_completion_date="2027-08-10",
            closure_comment="Remediation verified and closed.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    assert closed_act.remediation_status == RemediationStatus.COMPLETED
    # Original policy v1 untouched
    v1_reloaded = policy_repo.get_policy_by_id(policy_v1.id, db_path=db_path)
    assert v1_reloaded is not None
    assert v1_reloaded.text == "Original Policy v1: Retain transaction records for 5 years."

    f_final = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_final is not None
    assert f_final.remediation_status == FindingRemediationStatus.REMEDIATION_COMPLETED

    metrics = get_remediation_dashboard_metrics(db_path=db_path)
    assert metrics.status_counts[RemediationStatus.COMPLETED.value] == 1
    assert metrics.evidence_counts[RemediationEvidenceStatus.ACCEPTED.value] == 1

    # Render Streamlit page AFTER closure -> zero exceptions
    at_after = AppTest.from_file(
        str(PROJECT_ROOT / "app" / "pages" / "9_Remediation_Tracking.py")
    ).run(timeout=30)
    assert not at_after.exception
    get_settings(reload=True)
