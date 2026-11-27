"""Stage 9 compliance officer review, approval, and audit workflow engine."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config.settings import get_settings
from database.repositories import actions as action_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionGenerationStatus,
    ActionRecord,
    ActionReviewState,
    ActionStatus,
    AmendmentGenerationStatus,
    AmendmentReviewState,
    ApprovedActionData,
    ApprovedAmendmentData,
    CitationStatus,
    DueDateType,
    ExecutionStatus,
    FindingRecord,
    FindingStatus,
    PolicyAmendmentDraftRecord,
    PolicyAmendmentType,
    ReviewDecision,
    ReviewEntityType,
    ReviewEventCreate,
    ReviewState,
    ReviewTransactionResult,
    ReviewerIdentity,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.review_workflow")

_ALLOWED_REVIEWER_ROLES = {"COMPLIANCE_REVIEWER", "COMPLIANCE_OFFICER", "ADMIN"}

_FINDING_TRANSITIONS: dict[tuple[ReviewState, ReviewDecision], ReviewState] = {
    (ReviewState.PENDING, ReviewDecision.START_REVIEW): ReviewState.IN_REVIEW,
    (ReviewState.PENDING, ReviewDecision.APPROVE): ReviewState.APPROVED,
    (ReviewState.PENDING, ReviewDecision.REJECT): ReviewState.REJECTED,
    (ReviewState.PENDING, ReviewDecision.REQUEST_REANALYSIS): ReviewState.REQUIRES_REANALYSIS,
    (ReviewState.IN_REVIEW, ReviewDecision.APPROVE): ReviewState.APPROVED,
    (ReviewState.IN_REVIEW, ReviewDecision.REJECT): ReviewState.REJECTED,
    (ReviewState.IN_REVIEW, ReviewDecision.REQUEST_REANALYSIS): ReviewState.REQUIRES_REANALYSIS,
    (
        ReviewState.REQUIRES_REANALYSIS,
        ReviewDecision.MARK_REANALYSIS_COMPLETED,
    ): ReviewState.PENDING,
}

_ACTION_TRANSITIONS: dict[tuple[ActionReviewState, ReviewDecision], ActionReviewState] = {
    (ActionReviewState.PENDING_REVIEW, ReviewDecision.START_REVIEW): ActionReviewState.IN_REVIEW,
    (ActionReviewState.PENDING_REVIEW, ReviewDecision.EDIT): ActionReviewState.IN_REVIEW,
    (ActionReviewState.PENDING_REVIEW, ReviewDecision.APPROVE): ActionReviewState.APPROVED,
    (ActionReviewState.PENDING_REVIEW, ReviewDecision.REJECT): ActionReviewState.REJECTED,
    (
        ActionReviewState.PENDING_REVIEW,
        ReviewDecision.REQUEST_REVISION,
    ): ActionReviewState.REVISION_REQUESTED,
    (ActionReviewState.IN_REVIEW, ReviewDecision.EDIT): ActionReviewState.IN_REVIEW,
    (ActionReviewState.IN_REVIEW, ReviewDecision.APPROVE): ActionReviewState.APPROVED,
    (ActionReviewState.IN_REVIEW, ReviewDecision.REJECT): ActionReviewState.REJECTED,
    (
        ActionReviewState.IN_REVIEW,
        ReviewDecision.REQUEST_REVISION,
    ): ActionReviewState.REVISION_REQUESTED,
    (
        ActionReviewState.REVISION_REQUESTED,
        ReviewDecision.START_REVIEW,
    ): ActionReviewState.IN_REVIEW,
    (ActionReviewState.REVISION_REQUESTED, ReviewDecision.EDIT): ActionReviewState.IN_REVIEW,
    (ActionReviewState.REVISION_REQUESTED, ReviewDecision.APPROVE): ActionReviewState.APPROVED,
    (ActionReviewState.REVISION_REQUESTED, ReviewDecision.REJECT): ActionReviewState.REJECTED,
}

_AMENDMENT_TRANSITIONS: dict[tuple[AmendmentReviewState, ReviewDecision], AmendmentReviewState] = {
    (
        AmendmentReviewState.PENDING_REVIEW,
        ReviewDecision.START_REVIEW,
    ): AmendmentReviewState.IN_REVIEW,
    (AmendmentReviewState.PENDING_REVIEW, ReviewDecision.EDIT): AmendmentReviewState.IN_REVIEW,
    (AmendmentReviewState.PENDING_REVIEW, ReviewDecision.APPROVE): AmendmentReviewState.APPROVED,
    (AmendmentReviewState.PENDING_REVIEW, ReviewDecision.REJECT): AmendmentReviewState.REJECTED,
    (
        AmendmentReviewState.PENDING_REVIEW,
        ReviewDecision.REQUEST_REVISION,
    ): AmendmentReviewState.REVISION_REQUESTED,
    (AmendmentReviewState.IN_REVIEW, ReviewDecision.EDIT): AmendmentReviewState.IN_REVIEW,
    (AmendmentReviewState.IN_REVIEW, ReviewDecision.APPROVE): AmendmentReviewState.APPROVED,
    (AmendmentReviewState.IN_REVIEW, ReviewDecision.REJECT): AmendmentReviewState.REJECTED,
    (
        AmendmentReviewState.IN_REVIEW,
        ReviewDecision.REQUEST_REVISION,
    ): AmendmentReviewState.REVISION_REQUESTED,
    (
        AmendmentReviewState.REVISION_REQUESTED,
        ReviewDecision.START_REVIEW,
    ): AmendmentReviewState.IN_REVIEW,
    (AmendmentReviewState.REVISION_REQUESTED, ReviewDecision.EDIT): AmendmentReviewState.IN_REVIEW,
    (
        AmendmentReviewState.REVISION_REQUESTED,
        ReviewDecision.APPROVE,
    ): AmendmentReviewState.APPROVED,
    (AmendmentReviewState.REVISION_REQUESTED, ReviewDecision.REJECT): AmendmentReviewState.REJECTED,
}


@dataclass(frozen=True)
class ReviewDashboardSummary:
    """Separate queue metrics across findings, corrective actions, and policy amendments."""

    finding_counts: dict[str, int]
    action_counts: dict[str, int]
    amendment_counts: dict[str, int]
    total_audit_events: int


def get_demo_reviewer_identity(*, reload_settings: bool = False) -> ReviewerIdentity:
    """Return configured non-production demo reviewer identity (replaceable with SSO/RBAC later)."""
    settings = get_settings(reload=reload_settings)
    return ReviewerIdentity(
        reviewer_id=settings.demo_reviewer_id,
        display_name=settings.demo_reviewer_name,
        role=settings.demo_reviewer_role,
        is_demo_identity=settings.review_demo_mode,
        identity_mode="DEMO_MODE" if settings.review_demo_mode else "EXTERNAL_CONFIGURED",
    )


def ensure_reviewer_authorized(reviewer: ReviewerIdentity) -> None:
    """Verify the acting reviewer identity holds an authorized review role."""
    if not reviewer.reviewer_id.strip():
        raise ValidationError("Reviewer identity must specify a non-empty reviewer_id.")
    if reviewer.role.strip().upper() not in _ALLOWED_REVIEWER_ROLES:
        raise ValidationError(
            f"Reviewer role '{reviewer.role}' is not authorized to submit review decisions."
        )


def _clean_comment(comment: str | None) -> str | None:
    if comment is None:
        return None
    stripped = comment.strip()
    return stripped or None


def _require_comment(comment: str | None, decision: ReviewDecision, extra_reason: str = "") -> str:
    cleaned = _clean_comment(comment)
    if not cleaned:
        detail = f" ({extra_reason})" if extra_reason else ""
        raise ValidationError(
            f"A review comment is required when submitting '{decision.value}'{detail}."
        )
    return cleaned


def _serialize_snapshot(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=True)


def get_finding_limitation_reasons(
    finding: FindingRecord,
    db_path: Path | None = None,
) -> list[str]:
    """Identify citation, evidence, or ambiguity limitations requiring reviewer acknowledgment."""
    reasons: list[str] = []
    if finding.status == FindingStatus.MANUAL_CHECK:
        reasons.append("Finding status is Manual Check.")
    if finding.ambiguity_flag:
        reasons.append("Finding is flagged as ambiguous.")

    cit = (finding.citation_status or "").strip().lower()
    if cit in {"unverified", "missing"}:
        reasons.append("Regulatory citation is Unverified.")
    else:
        obligation = obligation_repo.get_obligation_by_id(finding.obligation_id, db_path=db_path)
        if obligation and obligation.citation_status == CitationStatus.UNVERIFIED:
            reasons.append("Linked regulatory obligation citation is Unverified.")

    ev = (finding.evidence_status or "").strip().lower()
    if any(
        token in ev
        for token in ("insufficient", "no_policy", "manual", "unmapped", "uncertain", "contradict")
    ):
        reasons.append(f"Policy/control evidence status is '{finding.evidence_status}'.")

    return reasons


def submit_finding_decision(
    *,
    finding_id: str,
    decision: ReviewDecision | str,
    reviewer: ReviewerIdentity | None = None,
    comment: str | None = None,
    expected_review_version: int | None = None,
    acknowledge_limitations: bool = False,
    db_path: Path | None = None,
) -> ReviewTransactionResult:
    """Validate and atomically apply a compliance officer decision to a finding."""
    acting_reviewer = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting_reviewer)
    parsed_decision = ReviewDecision(decision)

    finding = finding_repo.get_finding_by_id(finding_id, db_path=db_path)
    if finding is None:
        raise DatabaseError(f"Finding '{finding_id}' was not found.")
    if not finding.is_current:
        raise ValidationError("Historical finding versions cannot be reviewed.")

    current_state = finding.review_state
    target_state = _FINDING_TRANSITIONS.get((current_state, parsed_decision))
    if target_state is None:
        raise ValidationError(
            f"Invalid finding review transition: cannot apply '{parsed_decision.value}' "
            f"from state '{current_state.value}'."
        )

    cleaned_comment = _clean_comment(comment)
    if parsed_decision in {ReviewDecision.REJECT, ReviewDecision.REQUEST_REANALYSIS}:
        cleaned_comment = _require_comment(cleaned_comment, parsed_decision)

    effective_ack = finding.acknowledged_limitations or acknowledge_limitations
    if parsed_decision == ReviewDecision.APPROVE:
        limitation_reasons = get_finding_limitation_reasons(finding, db_path=db_path)
        if limitation_reasons:
            if not acknowledge_limitations:
                raise ValidationError(
                    "Explicit limitation acknowledgment is required before approving this finding: "
                    + " ".join(limitation_reasons)
                )
            cleaned_comment = _require_comment(
                cleaned_comment,
                parsed_decision,
                "explicit rationale required when approving a finding with verification/evidence limitations",
            )
            effective_ack = True

    expected_version = (
        expected_review_version if expected_review_version is not None else finding.review_version
    )
    now = utc_now_iso()

    old_snapshot = _serialize_snapshot(
        {
            "review_state": current_state.value,
            "review_version": finding.review_version,
            "acknowledged_limitations": finding.acknowledged_limitations,
        }
    )
    new_snapshot = _serialize_snapshot(
        {
            "review_state": target_state.value,
            "review_version": finding.review_version + 1,
            "acknowledged_limitations": effective_ack,
        }
    )

    event_type = (
        "REANALYSIS_COMPLETED"
        if parsed_decision == ReviewDecision.MARK_REANALYSIS_COMPLETED
        else "REVIEW_DECISION"
    )
    audit_event = ReviewEventCreate(
        entity_type=ReviewEntityType.FINDING,
        entity_id=finding.id,
        finding_id=finding.id,
        event_type=event_type,
        reviewer_id=acting_reviewer.reviewer_id,
        reviewer_display_name=acting_reviewer.display_name,
        is_demo_identity=acting_reviewer.is_demo_identity,
        decision=parsed_decision,
        previous_state=current_state.value,
        new_state=target_state.value,
        old_value=old_snapshot,
        new_value=new_snapshot,
        comment=cleaned_comment,
        generation_version=finding.analysis_version,
        timestamp=now,
    )

    updated_finding, event_record = finding_repo.update_finding_review_atomic(
        finding_id=finding.id,
        expected_review_state=current_state,
        expected_review_version=expected_version,
        new_review_state=target_state,
        reviewed_by=acting_reviewer.reviewer_id,
        review_comment=cleaned_comment,
        acknowledged_limitations=effective_ack,
        audit_event=audit_event,
        reviewed_at=now,
        db_path=db_path,
    )
    logger.info(
        "Finding %s review updated: %s -> %s by %s (version=%s)",
        updated_finding.id,
        current_state.value,
        target_state.value,
        acting_reviewer.reviewer_id,
        updated_finding.review_version,
    )
    return ReviewTransactionResult(
        entity_type=ReviewEntityType.FINDING,
        entity_id=updated_finding.id,
        finding_id=updated_finding.id,
        previous_state=current_state.value,
        new_state=target_state.value,
        new_review_version=updated_finding.review_version,
        review_event=event_record,
    )


def start_finding_review(
    finding_id: str,
    *,
    reviewer: ReviewerIdentity | None = None,
    comment: str | None = None,
    expected_review_version: int | None = None,
    db_path: Path | None = None,
) -> ReviewTransactionResult:
    """Convenience helper to move a Pending finding into In Review."""
    return submit_finding_decision(
        finding_id=finding_id,
        decision=ReviewDecision.START_REVIEW,
        reviewer=reviewer,
        comment=comment,
        expected_review_version=expected_review_version,
        db_path=db_path,
    )


def mark_finding_reanalysis_completed(
    finding_id: str,
    *,
    reviewer: ReviewerIdentity | None = None,
    comment: str | None = None,
    expected_review_version: int | None = None,
    db_path: Path | None = None,
) -> ReviewTransactionResult:
    """Transition a finding from Requires Re-analysis back to Pending after reanalysis."""
    return submit_finding_decision(
        finding_id=finding_id,
        decision=ReviewDecision.MARK_REANALYSIS_COMPLETED,
        reviewer=reviewer,
        comment=comment or "Reanalysis completed; returned to review queue.",
        expected_review_version=expected_review_version,
        db_path=db_path,
    )


def submit_action_decision(
    *,
    action_id: str,
    decision: ReviewDecision | str,
    reviewer: ReviewerIdentity | None = None,
    comment: str | None = None,
    expected_review_version: int | None = None,
    approved_action_data: ApprovedActionData | None = None,
    db_path: Path | None = None,
) -> ReviewTransactionResult:
    """Validate and atomically review/edit/approve a corrective action without overwriting AI drafts."""
    acting_reviewer = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting_reviewer)
    parsed_decision = ReviewDecision(decision)

    action = action_repo.get_action_by_id(action_id, db_path=db_path)
    if action is None:
        raise DatabaseError(f"Corrective action '{action_id}' was not found.")
    if not action.is_current:
        raise ValidationError("Historical corrective action drafts cannot be reviewed.")

    current_state = action.review_state
    target_state = _ACTION_TRANSITIONS.get((current_state, parsed_decision))
    if target_state is None:
        raise ValidationError(
            f"Invalid corrective action transition: cannot apply '{parsed_decision.value}' "
            f"from state '{current_state.value}'."
        )

    cleaned_comment = _clean_comment(comment)
    if parsed_decision in {ReviewDecision.REJECT, ReviewDecision.REQUEST_REVISION}:
        cleaned_comment = _require_comment(cleaned_comment, parsed_decision)

    edits = approved_action_data or ApprovedActionData()
    next_title = (
        edits.approved_action_title
        if edits.approved_action_title is not None
        else (action.approved_action_title or action.action_title)
    )
    next_description = (
        edits.approved_action_description
        if edits.approved_action_description is not None
        else (action.approved_action_description or action.action_description)
    )
    next_department = (
        edits.approved_department
        if edits.approved_department is not None
        else (action.approved_department or action.department)
    )
    next_owner_role = (
        edits.approved_owner_role
        if edits.approved_owner_role is not None
        else (action.approved_owner_role or action.owner_role)
    )
    next_due_date = (
        edits.approved_due_date
        if edits.approved_due_date is not None
        else (action.approved_due_date or action.suggested_due_date)
    )
    next_verification = (
        edits.approved_verification_criteria
        if edits.approved_verification_criteria is not None
        else (action.approved_verification_criteria or action.verification_criteria)
    )

    if edits.approved_due_date_type is not None:
        next_due_date_type: DueDateType | None = edits.approved_due_date_type
    elif next_due_date is not None:
        if action.regulatory_deadline and next_due_date == action.regulatory_deadline:
            next_due_date_type = DueDateType.REGULATORY_DEADLINE
        else:
            next_due_date_type = action.approved_due_date_type or DueDateType.INTERNAL_TARGET
    else:
        next_due_date_type = action.approved_due_date_type

    if parsed_decision in {ReviewDecision.EDIT, ReviewDecision.APPROVE}:
        if not (next_description and next_description.strip()):
            raise ValidationError("Approved action description cannot be empty.")

    if parsed_decision == ReviewDecision.APPROVE:
        if action.generation_status in {
            ActionGenerationStatus.SKIPPED_NOT_APPLICABLE,
            ActionGenerationStatus.SKIPPED_COMPLIANT,
        }:
            raise ValidationError(
                f"Cannot approve action with generation status '{action.generation_status.value}'."
            )
        if action.generation_status in {
            ActionGenerationStatus.GENERATION_FAILED,
            ActionGenerationStatus.MANUAL_REVIEW_REQUIRED,
        }:
            cleaned_comment = _require_comment(
                cleaned_comment,
                parsed_decision,
                f"action has generation status '{action.generation_status.value}'",
            )

    if target_state == ActionReviewState.APPROVED:
        next_action_status = ActionStatus.APPROVED
        next_exec_status = ExecutionStatus.READY_FOR_EXECUTION
    elif target_state == ActionReviewState.REJECTED:
        next_action_status = ActionStatus.REJECTED
        next_exec_status = ExecutionStatus.CANCELLED
        # Preserve prior approved fields as None unless already saved before rejection
        if parsed_decision == ReviewDecision.REJECT and action.approved_action_description is None:
            next_title = action.approved_action_title
            next_description = action.approved_action_description
            next_department = action.approved_department
            next_owner_role = action.approved_owner_role
            next_due_date = action.approved_due_date
            next_due_date_type = action.approved_due_date_type
            next_verification = action.approved_verification_criteria
    elif target_state in {ActionReviewState.IN_REVIEW, ActionReviewState.REVISION_REQUESTED}:
        next_action_status = ActionStatus.PENDING_APPROVAL
        next_exec_status = ExecutionStatus.NOT_STARTED
    else:
        next_action_status = action.action_status
        next_exec_status = action.execution_status

    expected_version = (
        expected_review_version if expected_review_version is not None else action.review_version
    )
    now = utc_now_iso()

    old_snapshot = _serialize_snapshot(
        {
            "review_state": current_state.value,
            "review_version": action.review_version,
            "approved_action_title": action.approved_action_title,
            "approved_action_description": action.approved_action_description,
            "approved_department": action.approved_department,
            "approved_owner_role": action.approved_owner_role,
            "approved_due_date": action.approved_due_date,
            "approved_due_date_type": (
                action.approved_due_date_type.value if action.approved_due_date_type else None
            ),
            "approved_verification_criteria": action.approved_verification_criteria,
        }
    )
    new_snapshot = _serialize_snapshot(
        {
            "review_state": target_state.value,
            "review_version": action.review_version + 1,
            "approved_action_title": next_title,
            "approved_action_description": next_description,
            "approved_department": next_department,
            "approved_owner_role": next_owner_role,
            "approved_due_date": next_due_date,
            "approved_due_date_type": next_due_date_type.value if next_due_date_type else None,
            "approved_verification_criteria": next_verification,
            "execution_status": next_exec_status.value,
        }
    )

    event_type = "ACTION_EDIT" if parsed_decision == ReviewDecision.EDIT else "REVIEW_DECISION"
    audit_event = ReviewEventCreate(
        entity_type=ReviewEntityType.ACTION,
        entity_id=action.id,
        finding_id=action.finding_id,
        event_type=event_type,
        reviewer_id=acting_reviewer.reviewer_id,
        reviewer_display_name=acting_reviewer.display_name,
        is_demo_identity=acting_reviewer.is_demo_identity,
        decision=parsed_decision,
        previous_state=current_state.value,
        new_state=target_state.value,
        old_value=old_snapshot,
        new_value=new_snapshot,
        comment=cleaned_comment,
        generation_version=action.generation_version,
        timestamp=now,
    )

    updated_action, event_record = action_repo.update_action_review_atomic(
        action_id=action.id,
        expected_review_state=current_state,
        expected_review_version=expected_version,
        new_review_state=target_state,
        new_action_status=next_action_status,
        new_execution_status=next_exec_status,
        reviewed_by=acting_reviewer.reviewer_id,
        review_comment=cleaned_comment,
        approved_action_title=next_title,
        approved_action_description=next_description,
        approved_department=next_department,
        approved_owner_role=next_owner_role,
        approved_due_date=next_due_date,
        approved_due_date_type=next_due_date_type,
        approved_verification_criteria=next_verification,
        audit_event=audit_event,
        reviewed_at=now,
        db_path=db_path,
    )
    logger.info(
        "Action %s review updated: %s -> %s by %s (version=%s)",
        updated_action.id,
        current_state.value,
        target_state.value,
        acting_reviewer.reviewer_id,
        updated_action.review_version,
    )
    return ReviewTransactionResult(
        entity_type=ReviewEntityType.ACTION,
        entity_id=updated_action.id,
        finding_id=updated_action.finding_id,
        previous_state=current_state.value,
        new_state=target_state.value,
        new_review_version=updated_action.review_version,
        review_event=event_record,
    )


def submit_amendment_decision(
    *,
    amendment_id: str,
    decision: ReviewDecision | str,
    reviewer: ReviewerIdentity | None = None,
    comment: str | None = None,
    expected_review_version: int | None = None,
    approved_amendment_data: ApprovedAmendmentData | None = None,
    db_path: Path | None = None,
) -> ReviewTransactionResult:
    """Validate and atomically review/edit/approve a policy amendment draft without mutating policies."""
    acting_reviewer = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting_reviewer)
    parsed_decision = ReviewDecision(decision)

    amendment = amendment_repo.get_amendment_by_id(amendment_id, db_path=db_path)
    if amendment is None:
        raise DatabaseError(f"Policy amendment draft '{amendment_id}' was not found.")
    if not amendment.is_current:
        raise ValidationError("Historical policy amendment drafts cannot be reviewed.")

    current_state = amendment.review_state
    target_state = _AMENDMENT_TRANSITIONS.get((current_state, parsed_decision))
    if target_state is None:
        raise ValidationError(
            f"Invalid policy amendment transition: cannot apply '{parsed_decision.value}' "
            f"from state '{current_state.value}'."
        )

    edits = approved_amendment_data or ApprovedAmendmentData()
    cleaned_comment = _clean_comment(comment or edits.reviewer_comments)
    if parsed_decision in {ReviewDecision.REJECT, ReviewDecision.REQUEST_REVISION}:
        cleaned_comment = _require_comment(cleaned_comment, parsed_decision)

    next_title = (
        edits.approved_amendment_title
        if edits.approved_amendment_title is not None
        else (amendment.approved_amendment_title or amendment.amendment_title)
    )
    next_section = (
        edits.approved_target_section
        if edits.approved_target_section is not None
        else (amendment.approved_target_section or amendment.target_section)
    )
    next_wording = (
        edits.approved_wording
        if edits.approved_wording is not None
        else (amendment.approved_wording or amendment.proposed_wording)
    )

    if parsed_decision in {ReviewDecision.EDIT, ReviewDecision.APPROVE}:
        if amendment.amendment_type != PolicyAmendmentType.NO_AMENDMENT_REQUIRED:
            if not (next_wording and next_wording.strip()):
                raise ValidationError(
                    "Approved policy wording cannot be empty before editing or approving an amendment draft."
                )

    if parsed_decision == ReviewDecision.APPROVE:
        if amendment.generation_status in {
            AmendmentGenerationStatus.GENERATION_FAILED,
            AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED,
        }:
            cleaned_comment = _require_comment(
                cleaned_comment,
                parsed_decision,
                f"amendment has generation status '{amendment.generation_status.value}'",
            )

    if target_state == AmendmentReviewState.REJECTED and amendment.approved_wording is None:
        next_title = amendment.approved_amendment_title
        next_section = amendment.approved_target_section
        next_wording = amendment.approved_wording

    expected_version = (
        expected_review_version if expected_review_version is not None else amendment.review_version
    )
    now = utc_now_iso()

    old_snapshot = _serialize_snapshot(
        {
            "review_state": current_state.value,
            "review_version": amendment.review_version,
            "approved_amendment_title": amendment.approved_amendment_title,
            "approved_target_section": amendment.approved_target_section,
            "approved_wording": amendment.approved_wording,
        }
    )
    new_snapshot = _serialize_snapshot(
        {
            "review_state": target_state.value,
            "review_version": amendment.review_version + 1,
            "approved_amendment_title": next_title,
            "approved_target_section": next_section,
            "approved_wording": next_wording,
        }
    )

    event_type = "AMENDMENT_EDIT" if parsed_decision == ReviewDecision.EDIT else "REVIEW_DECISION"
    audit_event = ReviewEventCreate(
        entity_type=ReviewEntityType.POLICY_AMENDMENT,
        entity_id=amendment.id,
        finding_id=amendment.finding_id,
        event_type=event_type,
        reviewer_id=acting_reviewer.reviewer_id,
        reviewer_display_name=acting_reviewer.display_name,
        is_demo_identity=acting_reviewer.is_demo_identity,
        decision=parsed_decision,
        previous_state=current_state.value,
        new_state=target_state.value,
        old_value=old_snapshot,
        new_value=new_snapshot,
        comment=cleaned_comment,
        generation_version=amendment.generation_version,
        timestamp=now,
    )

    updated_amendment, event_record = amendment_repo.update_amendment_review_atomic(
        amendment_id=amendment.id,
        expected_review_state=current_state,
        expected_review_version=expected_version,
        new_review_state=target_state,
        reviewed_by=acting_reviewer.reviewer_id,
        reviewer_comments=cleaned_comment,
        approved_amendment_title=next_title,
        approved_target_section=next_section,
        approved_wording=next_wording,
        audit_event=audit_event,
        reviewed_at=now,
        db_path=db_path,
    )
    logger.info(
        "Policy amendment %s review updated: %s -> %s by %s (version=%s)",
        updated_amendment.id,
        current_state.value,
        target_state.value,
        acting_reviewer.reviewer_id,
        updated_amendment.review_version,
    )
    return ReviewTransactionResult(
        entity_type=ReviewEntityType.POLICY_AMENDMENT,
        entity_id=updated_amendment.id,
        finding_id=updated_amendment.finding_id,
        previous_state=current_state.value,
        new_state=target_state.value,
        new_review_version=updated_amendment.review_version,
        review_event=event_record,
    )


def get_review_dashboard_summary(db_path: Path | None = None) -> ReviewDashboardSummary:
    """Compute separate queue counts for findings, actions, policy amendments, and audit events."""
    findings = [f for f in finding_repo.get_findings(db_path=db_path) if f.is_current]
    actions = action_repo.get_all_actions(current_only=True, db_path=db_path)
    amendments = amendment_repo.get_all_amendments(current_only=True, db_path=db_path)
    events = review_repo.get_all_review_events(db_path=db_path)

    finding_counts = {state.value: 0 for state in ReviewState}
    for f in findings:
        finding_counts[f.review_state.value] = finding_counts.get(f.review_state.value, 0) + 1

    action_counts = {state.value: 0 for state in ActionReviewState}
    for a in actions:
        action_counts[a.review_state.value] = action_counts.get(a.review_state.value, 0) + 1

    amendment_counts = {state.value: 0 for state in AmendmentReviewState}
    for d in amendments:
        amendment_counts[d.review_state.value] = amendment_counts.get(d.review_state.value, 0) + 1

    return ReviewDashboardSummary(
        finding_counts=finding_counts,
        action_counts=action_counts,
        amendment_counts=amendment_counts,
        total_audit_events=len(events),
    )


__all__ = [
    "ReviewDashboardSummary",
    "ensure_reviewer_authorized",
    "get_demo_reviewer_identity",
    "get_finding_limitation_reasons",
    "get_review_dashboard_summary",
    "mark_finding_reanalysis_completed",
    "start_finding_review",
    "submit_action_decision",
    "submit_amendment_decision",
    "submit_finding_decision",
]
