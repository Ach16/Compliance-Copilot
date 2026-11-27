"""Stage 10 tests for closure verification guards, reopening, and multi-action finding status."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.evidence_management import submit_evidence_file, verify_evidence_decision
from core.remediation import close_remediation_action, update_remediation_progress
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    ActionCreate,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    ClosureDecision,
    ClosureOutcome,
    DocumentCreate,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    FindingCreate,
    FindingRemediationStatus,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    RemediationEvidenceType,
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import ValidationError


def _setup_multi_action_finding(tmp_path: Path):
    db_path = tmp_path / "closure.db"
    storage_dir = tmp_path / "ev_store"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="DPDP Consent Framework",
            authority=Authority.MEITY,
            file_name="dpdp_consent.pdf",
            file_path="data/circulars/dpdp_consent.pdf",
            file_hash="hash_closure_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="7.1",
            page_number=2,
            clause_text="Provide itemized withdrawal mechanism.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Provide itemized consent withdrawal.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Provide itemized withdrawal mechanism.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                2,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.HIGH,
            severity_score=48,
            review_priority=3,
            analysis_summary="Withdrawal portal missing.",
        ),
        db_path=db_path,
    )
    a1 = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Launch itemized consent withdrawal UI.",
            verification_criteria="QA sign-off and production screenshot.",
        ),
        db_path=db_path,
    )
    a2 = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Publish updated customer consent notice.",
            verification_criteria="Signed privacy notice PDF.",
        ),
        db_path=db_path,
    )
    a_no_criteria = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Action missing verification criteria.",
            verification_criteria=None,
        ),
        db_path=db_path,
    )

    reviewer = ReviewerIdentity(
        reviewer_id="demo_compliance_officer",
        display_name="Demo Compliance Officer",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    for act in (a1, a2, a_no_criteria):
        submit_action_decision(
            action_id=act.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="Approved.",
            db_path=db_path,
        )
    return db_path, storage_dir, finding, a1, a2, a_no_criteria, reviewer


def _advance_to_verification(db_path: Path, action_id: str, storage_dir: Path, reviewer: ReviewerIdentity, fname: str, payload: bytes):
    update_remediation_progress(
        RemediationUpdate(action_id=action_id, new_status=RemediationStatus.IN_PROGRESS, progress_percentage=50),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=action_id, new_status=RemediationStatus.PENDING_EVIDENCE),
        reviewer=reviewer,
        db_path=db_path,
    )
    ev = submit_evidence_file(
        action_id=action_id,
        evidence_type=RemediationEvidenceType.SYSTEM_SCREENSHOT if fname.endswith(".png") else RemediationEvidenceType.POLICY_DOCUMENT,
        title=f"Evidence for {fname}",
        description="Submitted remediation proof.",
        original_filename=fname,
        file_bytes=payload,
        submitted_by="eng_owner",
        storage_dir=storage_dir,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=action_id, new_status=RemediationStatus.EVIDENCE_SUBMITTED),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=action_id, new_status=RemediationStatus.VERIFICATION_IN_PROGRESS),
        reviewer=reviewer,
        db_path=db_path,
    )
    return ev


def test_closure_guards_rejection_reopen_and_multi_action_finding(tmp_path: Path) -> None:
    db_path, storage_dir, finding, a1, a2, a_no_crit, reviewer = _setup_multi_action_finding(tmp_path)

    ev1 = _advance_to_verification(db_path, a1.id, storage_dir, reviewer, "ui.png", b"\x89PNG\r\n\x1a\nui")
    # Cannot close while evidence is still SUBMITTED (unverified)
    with pytest.raises(ValidationError, match="unverified or requires additional evidence"):
        close_remediation_action(
            ClosureDecision(
                action_id=a1.id,
                decision=ClosureOutcome.CLOSED_VERIFIED,
                reviewer_id=reviewer.reviewer_id,
                verification_summary="Trying too early",
                accepted_evidence_ids=[ev1.id],
                actual_completion_date="2027-07-01",
                closure_comment="Early close attempt.",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # Reject closure -> moves action to REWORK_REQUIRED
    rej_act, _ = close_remediation_action(
        ClosureDecision(
            action_id=a1.id,
            decision=ClosureOutcome.CLOSURE_REJECTED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="UI screenshot omitted consent toggle.",
            closure_comment="Rework required to show granular toggles.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert rej_act.remediation_status == RemediationStatus.REWORK_REQUIRED

    # Accept evidence, resume to VERIFICATION_IN_PROGRESS, and close cleanly
    verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev1.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Verified withdrawal flow.",
        ),
        reviewer=reviewer,
        expected_action_id=a1.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=a1.id, new_status=RemediationStatus.EVIDENCE_SUBMITTED),
        reviewer=reviewer,
        db_path=db_path,
    )
    update_remediation_progress(
        RemediationUpdate(action_id=a1.id, new_status=RemediationStatus.VERIFICATION_IN_PROGRESS),
        reviewer=reviewer,
        db_path=db_path,
    )

    # Missing actual_completion_date rejected
    with pytest.raises(ValidationError, match="actual_completion_date is required"):
        close_remediation_action(
            ClosureDecision(
                action_id=a1.id,
                decision=ClosureOutcome.CLOSED_VERIFIED,
                reviewer_id=reviewer.reviewer_id,
                verification_summary="Verified.",
                accepted_evidence_ids=[ev1.id],
                actual_completion_date=None,
                closure_comment="Missing completion date.",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    closed_1, _ = close_remediation_action(
        ClosureDecision(
            action_id=a1.id,
            decision=ClosureOutcome.CLOSED_VERIFIED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="Withdrawal portal verified against QA criteria.",
            accepted_evidence_ids=[ev1.id],
            actual_completion_date="2027-07-05",
            closure_comment="Action 1 closed.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert closed_1.remediation_status == RemediationStatus.COMPLETED

    # Finding remains IN_PROGRESS while a2 and a_no_crit remain open
    f_mid = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_mid is not None
    assert f_mid.remediation_status == FindingRemediationStatus.IN_PROGRESS

    # Action without verification criteria cannot close verified
    ev_nc = _advance_to_verification(db_path, a_no_crit.id, storage_dir, reviewer, "nc.pdf", b"%PDF-1.4 nocrit")
    verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev_nc.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Checked file.",
        ),
        reviewer=reviewer,
        expected_action_id=a_no_crit.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    with pytest.raises(ValidationError, match="without defined verification criteria"):
        close_remediation_action(
            ClosureDecision(
                action_id=a_no_crit.id,
                decision=ClosureOutcome.CLOSED_VERIFIED,
                reviewer_id=reviewer.reviewer_id,
                verification_summary="Trying to close without criteria",
                accepted_evidence_ids=[ev_nc.id],
                actual_completion_date="2027-07-06",
                closure_comment="Close.",
            ),
            reviewer=reviewer,
            db_path=db_path,
        )

    # Cancel a_no_crit (non-mandatory/superseded), complete a2 -> Finding becomes REMEDIATION_COMPLETED
    update_remediation_progress(
        RemediationUpdate(
            action_id=a_no_crit.id,
            new_status=RemediationStatus.CANCELLED,
            comment="Cancelled due to duplicate scope with Action 1.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    ev2 = _advance_to_verification(db_path, a2.id, storage_dir, reviewer, "notice.pdf", b"%PDF-1.4 notice")
    verify_evidence_decision(
        EvidenceVerificationDecision(
            evidence_id=ev2.id,
            decision=RemediationEvidenceStatus.ACCEPTED,
            reviewer_id=reviewer.reviewer_id,
            verification_notes="Verified notice wording.",
        ),
        reviewer=reviewer,
        expected_action_id=a2.id,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    close_remediation_action(
        ClosureDecision(
            action_id=a2.id,
            decision=ClosureOutcome.CLOSED_VERIFIED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="Verified signed notice.",
            accepted_evidence_ids=[ev2.id],
            actual_completion_date="2027-07-08",
            closure_comment="Action 2 closed.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )

    f_done = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_done is not None
    assert f_done.remediation_status == FindingRemediationStatus.REMEDIATION_COMPLETED
    # Stage 7 gap status and Stage 9 review_state remain intact
    assert f_done.status == FindingStatus.NON_COMPLIANT

    # Reopening closed action moves finding back to IN_PROGRESS
    reopened, _ = close_remediation_action(
        ClosureDecision(
            action_id=a1.id,
            decision=ClosureOutcome.REOPENED,
            reviewer_id=reviewer.reviewer_id,
            verification_summary="Regression found in mobile consent UI.",
            closure_comment="Reopened for patch verification.",
        ),
        reviewer=reviewer,
        db_path=db_path,
    )
    assert reopened.remediation_status == RemediationStatus.REWORK_REQUIRED
    f_reopened = finding_repo.get_finding_by_id(finding.id, db_path=db_path)
    assert f_reopened is not None
    assert f_reopened.remediation_status == FindingRemediationStatus.IN_PROGRESS
