"""Stage 10 remediation lifecycle tracking, assignment, due dates, closure, and amendment linking."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from config.settings import get_settings
from core.review_workflow import ensure_reviewer_authorized, get_demo_reviewer_identity
from database.repositories import actions as action_repo
from database.repositories import findings as finding_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import remediation as rem_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.schemas import (
    ActionRecord,
    ActionReviewState,
    ActionStatus,
    AmendmentReviewState,
    AssignmentRequest,
    ClosureDecision,
    ClosureOutcome,
    DueDateUpdateRequest,
    RemediationEvidenceStatus,
    ExecutionStatus,
    FindingRecord,
    RemediationEntityType,
    RemediationEventCreate,
    RemediationEventRecord,
    RemediationStatus,
    RemediationUpdate,
    ReviewerIdentity,
)
from utils.date_utils import utc_now, utc_now_iso
from utils.exceptions import DatabaseError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.remediation")

_REMEDIATION_TRANSITIONS: dict[tuple[RemediationStatus, RemediationStatus], bool] = {
    (RemediationStatus.NOT_STARTED, RemediationStatus.IN_PROGRESS): True,
    (RemediationStatus.NOT_STARTED, RemediationStatus.CANCELLED): True,
    (RemediationStatus.IN_PROGRESS, RemediationStatus.IN_PROGRESS): True,
    (RemediationStatus.IN_PROGRESS, RemediationStatus.BLOCKED): True,
    (RemediationStatus.IN_PROGRESS, RemediationStatus.PENDING_EVIDENCE): True,
    (RemediationStatus.IN_PROGRESS, RemediationStatus.EVIDENCE_SUBMITTED): True,
    (RemediationStatus.IN_PROGRESS, RemediationStatus.CANCELLED): True,
    (RemediationStatus.BLOCKED, RemediationStatus.IN_PROGRESS): True,
    (RemediationStatus.BLOCKED, RemediationStatus.CANCELLED): True,
    (RemediationStatus.PENDING_EVIDENCE, RemediationStatus.EVIDENCE_SUBMITTED): True,
    (RemediationStatus.PENDING_EVIDENCE, RemediationStatus.IN_PROGRESS): True,
    (RemediationStatus.PENDING_EVIDENCE, RemediationStatus.BLOCKED): True,
    (RemediationStatus.PENDING_EVIDENCE, RemediationStatus.CANCELLED): True,
    (RemediationStatus.EVIDENCE_SUBMITTED, RemediationStatus.VERIFICATION_IN_PROGRESS): True,
    (RemediationStatus.EVIDENCE_SUBMITTED, RemediationStatus.REWORK_REQUIRED): True,
    (RemediationStatus.EVIDENCE_SUBMITTED, RemediationStatus.CANCELLED): True,
    (RemediationStatus.VERIFICATION_IN_PROGRESS, RemediationStatus.REWORK_REQUIRED): True,
    (RemediationStatus.VERIFICATION_IN_PROGRESS, RemediationStatus.CANCELLED): True,
    (RemediationStatus.REWORK_REQUIRED, RemediationStatus.IN_PROGRESS): True,
    (RemediationStatus.REWORK_REQUIRED, RemediationStatus.EVIDENCE_SUBMITTED): True,
    (RemediationStatus.REWORK_REQUIRED, RemediationStatus.BLOCKED): True,
    (RemediationStatus.REWORK_REQUIRED, RemediationStatus.CANCELLED): True,
}


@dataclass(frozen=True)
class DueDateAssessment:
    """Deterministic assessment separating internal target dates from regulatory deadlines."""

    effective_due_date: str | None
    due_date_source: str | None
    is_overdue: bool
    is_due_soon: bool
    days_remaining: int | None
    regulatory_deadline: str | None
    is_regulatory_overdue: bool


@dataclass(frozen=True)
class RemediationDashboardMetrics:
    """Aggregate Stage 10 remediation and evidence counters."""

    total_approved_actions: int
    status_counts: dict[str, int]
    overdue_count: int
    due_soon_count: int
    on_track_count: int
    evidence_counts: dict[str, int]


def ensure_action_remediation_eligible(
    action_id: str,
    *,
    db_path: Path | None = None,
) -> tuple[ActionRecord, FindingRecord]:
    """Validate that an action is current, Stage 9-approved, and linked to an existing finding."""
    action = action_repo.get_action_by_id(action_id, db_path=db_path)
    if action is None:
        raise DatabaseError(f"Corrective action '{action_id}' was not found.")
    if not action.is_current:
        raise ValidationError("Historical corrective actions cannot enter remediation tracking.")
    if action.review_state != ActionReviewState.APPROVED:
        raise ValidationError(
            f"Action '{action.id}' is not eligible for remediation tracking "
            f"(review_state='{action.review_state.value}'; must be APPROVED)."
        )
    finding = finding_repo.get_finding_by_id(action.finding_id, db_path=db_path)
    if finding is None:
        raise DatabaseError(
            f"Parent finding '{action.finding_id}' for action '{action.id}' was not found."
        )
    return action, finding


def get_eligible_remediation_actions(db_path: Path | None = None) -> list[ActionRecord]:
    """Return all Stage 9-approved current corrective actions."""
    return rem_repo.get_approved_actions_for_remediation(db_path=db_path)


def _parse_yyyy_mm_dd(value: str | None) -> date | None:
    if not value or not value.strip():
        return None
    return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()


def evaluate_due_date_status(
    action: ActionRecord,
    *,
    reference_date: date | str | None = None,
    allow_suggested_fallback: bool = False,
    due_soon_days: int | None = None,
) -> DueDateAssessment:
    """Deterministically evaluate internal due-date and regulatory deadline posture."""
    if isinstance(reference_date, date):
        ref = reference_date
    elif isinstance(reference_date, str):
        ref = datetime.strptime(reference_date.strip()[:10], "%Y-%m-%d").date()
    else:
        ref = utc_now().date()

    soon_window = (
        due_soon_days if due_soon_days is not None else get_settings().remediation_due_soon_days
    )

    effective_str: str | None = None
    source: str | None = None
    if action.remediation_due_date:
        effective_str = action.remediation_due_date
        source = "REMEDIATION_UPDATED"
    elif action.approved_due_date:
        effective_str = action.approved_due_date
        source = "APPROVED_DUE_DATE"
    elif allow_suggested_fallback and action.suggested_due_date:
        effective_str = action.suggested_due_date
        source = "SUGGESTED_FALLBACK"

    is_terminal = action.remediation_status in {
        RemediationStatus.COMPLETED,
        RemediationStatus.CANCELLED,
    }

    effective_date = _parse_yyyy_mm_dd(effective_str)
    days_remaining: int | None = None
    is_overdue = False
    is_due_soon = False
    if effective_date is not None and not is_terminal:
        days_remaining = (effective_date - ref).days
        is_overdue = ref > effective_date
        is_due_soon = 0 <= days_remaining <= soon_window

    reg_date = _parse_yyyy_mm_dd(action.regulatory_deadline)
    is_reg_overdue = bool(reg_date is not None and not is_terminal and ref > reg_date)

    return DueDateAssessment(
        effective_due_date=effective_str,
        due_date_source=source,
        is_overdue=is_overdue,
        is_due_soon=is_due_soon,
        days_remaining=days_remaining,
        regulatory_deadline=action.regulatory_deadline,
        is_regulatory_overdue=is_reg_overdue,
    )


def assign_remediation_action(
    request: AssignmentRequest,
    *,
    reviewer: ReviewerIdentity | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Assign or reassign an approved action (role-based when no employee directory exists)."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)
    action, _ = ensure_action_remediation_eligible(request.action_id, db_path=db_path)

    next_dept = (
        request.assigned_department.strip()
        if request.assigned_department and request.assigned_department.strip()
        else (action.assigned_department or action.approved_department or action.department)
    )
    next_role = (
        request.assigned_role.strip()
        if request.assigned_role and request.assigned_role.strip()
        else (action.assigned_role or action.approved_owner_role or action.owner_role)
    )
    if not next_dept and not next_role:
        raise ValidationError(
            "Assignment requires at least an assigned department or functional role."
        )

    next_owner = (
        request.assigned_owner.strip()
        if request.assigned_owner and request.assigned_owner.strip()
        else None
    )
    next_display = (
        request.assigned_display_name.strip()
        if request.assigned_display_name and request.assigned_display_name.strip()
        else None
    )
    if next_owner is None and next_display is not None:
        raise ValidationError(
            "assigned_display_name cannot be set without an explicit assigned_owner ID."
        )

    is_reassignment = bool(
        action.assigned_department or action.assigned_role or action.assigned_owner
    )
    reason = (request.reason or "").strip() or None
    if is_reassignment and not reason:
        raise ValidationError("A reassignment reason is required when changing an existing assignment.")

    old_snap = json.dumps(
        {
            "assigned_department": action.assigned_department,
            "assigned_role": action.assigned_role,
            "assigned_owner": action.assigned_owner,
            "assigned_display_name": action.assigned_display_name,
        },
        sort_keys=True,
    )
    new_snap = json.dumps(
        {
            "assigned_department": next_dept,
            "assigned_role": next_role,
            "assigned_owner": next_owner,
            "assigned_display_name": next_display,
        },
        sort_keys=True,
    )
    now = utc_now_iso()
    event = RemediationEventCreate(
        entity_type=RemediationEntityType.ACTION,
        entity_id=action.id,
        action_id=action.id,
        finding_id=action.finding_id,
        event_type="REASSIGNMENT" if is_reassignment else "ASSIGNMENT",
        previous_status=action.remediation_status.value,
        new_status=action.remediation_status.value,
        old_value=old_snap,
        new_value=new_snap,
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=reason or (request.assignment_notes.strip() if request.assignment_notes else None),
        created_at=now,
    )
    expected_ver = (
        request.expected_assignment_version
        if request.expected_assignment_version is not None
        else action.assignment_version
    )
    return rem_repo.assign_action_atomic(
        action_id=action.id,
        expected_assignment_version=expected_ver,
        assigned_department=next_dept,
        assigned_role=next_role,
        assigned_owner=next_owner,
        assigned_display_name=next_display,
        assigned_by=acting.reviewer_id,
        assignment_notes=request.assignment_notes,
        event=event,
        assigned_at=now,
        db_path=db_path,
    )


def update_remediation_due_date(
    request: DueDateUpdateRequest,
    *,
    reviewer: ReviewerIdentity | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Update internal remediation due date cleanly without touching regulatory deadlines."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)
    action, _ = ensure_action_remediation_eligible(request.action_id, db_path=db_path)

    if action.remediation_status in {RemediationStatus.COMPLETED, RemediationStatus.CANCELLED}:
        raise ValidationError(
            f"Cannot update due date for action in terminal state '{action.remediation_status.value}'."
        )
    cleaned_reason = request.reason.strip()
    if not cleaned_reason:
        raise ValidationError("A documented reason is required to change the remediation due date.")

    prior_date = action.remediation_due_date or action.approved_due_date
    now = utc_now_iso()
    event = RemediationEventCreate(
        entity_type=RemediationEntityType.ACTION,
        entity_id=action.id,
        action_id=action.id,
        finding_id=action.finding_id,
        event_type="DUE_DATE_CHANGED",
        previous_status=action.remediation_status.value,
        new_status=action.remediation_status.value,
        old_value=json.dumps({"remediation_due_date": prior_date}, sort_keys=True),
        new_value=json.dumps({"remediation_due_date": request.new_due_date}, sort_keys=True),
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=cleaned_reason,
        created_at=now,
    )
    expected_ver = (
        request.expected_remediation_version
        if request.expected_remediation_version is not None
        else action.remediation_version
    )
    return rem_repo.update_remediation_due_date_atomic(
        action_id=action.id,
        expected_remediation_version=expected_ver,
        new_due_date=request.new_due_date,
        reason=cleaned_reason,
        event=event,
        db_path=db_path,
    )


def _compute_progress_for_transition(
    current_status: RemediationStatus,
    current_progress: int,
    new_status: RemediationStatus,
    requested_progress: int | None,
) -> int:
    if new_status == RemediationStatus.NOT_STARTED:
        return 0
    if new_status == RemediationStatus.IN_PROGRESS:
        if requested_progress is not None:
            if not (1 <= requested_progress <= 99):
                raise ValidationError(
                    "IN_PROGRESS progress_percentage must be between 1 and 99 "
                    "(100% requires PENDING_EVIDENCE / verification workflow)."
                )
            return requested_progress
        if 1 <= current_progress <= 99:
            return current_progress
        return 10
    if new_status == RemediationStatus.BLOCKED:
        if requested_progress is not None and requested_progress != current_progress:
            raise ValidationError("BLOCKED status preserves previous progress_percentage.")
        return current_progress
    if new_status in {
        RemediationStatus.PENDING_EVIDENCE,
        RemediationStatus.EVIDENCE_SUBMITTED,
        RemediationStatus.VERIFICATION_IN_PROGRESS,
    }:
        return 100
    if new_status == RemediationStatus.REWORK_REQUIRED:
        if requested_progress is not None:
            if not (1 <= requested_progress <= 99):
                raise ValidationError(
                    "REWORK_REQUIRED progress_percentage must be recalculated between 1 and 99."
                )
            return requested_progress
        return min(current_progress, 80) if current_progress > 0 else 50
    if new_status == RemediationStatus.CANCELLED:
        return current_progress
    raise ValidationError(
        f"Status '{new_status.value}' cannot be set directly through progress updates."
    )


def _map_execution_and_action_status(
    remediation_status: RemediationStatus,
) -> tuple[ExecutionStatus, ActionStatus]:
    exec_map = {
        RemediationStatus.NOT_STARTED: ExecutionStatus.NOT_STARTED,
        RemediationStatus.IN_PROGRESS: ExecutionStatus.IN_PROGRESS,
        RemediationStatus.BLOCKED: ExecutionStatus.BLOCKED,
        RemediationStatus.PENDING_EVIDENCE: ExecutionStatus.PENDING_EVIDENCE,
        RemediationStatus.EVIDENCE_SUBMITTED: ExecutionStatus.EVIDENCE_SUBMITTED,
        RemediationStatus.VERIFICATION_IN_PROGRESS: ExecutionStatus.VERIFICATION_IN_PROGRESS,
        RemediationStatus.REWORK_REQUIRED: ExecutionStatus.REWORK_REQUIRED,
        RemediationStatus.COMPLETED: ExecutionStatus.COMPLETED,
        RemediationStatus.CANCELLED: ExecutionStatus.CANCELLED,
    }
    if remediation_status == RemediationStatus.COMPLETED:
        act_status = ActionStatus.COMPLETED
    elif remediation_status == RemediationStatus.CANCELLED:
        act_status = ActionStatus.REJECTED
    elif remediation_status == RemediationStatus.NOT_STARTED:
        act_status = ActionStatus.APPROVED
    else:
        act_status = ActionStatus.IN_PROGRESS
    return exec_map[remediation_status], act_status


def update_remediation_progress(
    update: RemediationUpdate,
    *,
    reviewer: ReviewerIdentity | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Transition an approved action through remediation execution (never directly to COMPLETED)."""
    acting = reviewer or get_demo_reviewer_identity()
    action, _ = ensure_action_remediation_eligible(update.action_id, db_path=db_path)

    current_status = action.remediation_status
    target_status = update.new_status

    if target_status == RemediationStatus.COMPLETED:
        raise ValidationError(
            "COMPLETED cannot be set via progress update or 100% entry; "
            "authorized closure verification is required."
        )
    if target_status == RemediationStatus.CANCELLED:
        ensure_reviewer_authorized(acting)
        if not (update.comment and update.comment.strip()):
            raise ValidationError("Authorized cancellation requires a documented comment/rationale.")

    if not _REMEDIATION_TRANSITIONS.get((current_status, target_status), False):
        raise ValidationError(
            f"Invalid remediation transition: '{current_status.value}' -> '{target_status.value}'."
        )

    if target_status == RemediationStatus.EVIDENCE_SUBMITTED:
        linked_ev = rem_evidence_repo.get_evidence_for_action(action.id, db_path=db_path)
        if not linked_ev:
            raise ValidationError(
                "Cannot transition to EVIDENCE_SUBMITTED without at least one submitted evidence file."
            )

    if target_status == RemediationStatus.VERIFICATION_IN_PROGRESS:
        ensure_reviewer_authorized(acting)
        linked_ev = rem_evidence_repo.get_evidence_for_action(action.id, db_path=db_path)
        if not linked_ev:
            raise ValidationError(
                "Cannot start verification without submitted evidence attached to the action."
            )

    blocker_insert: tuple[str, str, str, str | None, str] | None = None
    blocker_resolve: tuple[str, str] | None = None
    next_blocker_summary = action.blocker_summary
    now = utc_now_iso()

    if target_status == RemediationStatus.BLOCKED:
        b_desc = (update.blocker_description or "").strip()
        b_reason = (update.blocker_reason or "").strip()
        if not b_desc or not b_reason:
            raise ValidationError(
                "Transitioning to BLOCKED requires both blocker_description and blocker_reason."
            )
        blocker_insert = (
            b_desc,
            b_reason,
            now,
            update.expected_completion_date,
            acting.reviewer_id,
        )
        next_blocker_summary = b_desc

    if current_status == RemediationStatus.BLOCKED and target_status == RemediationStatus.IN_PROGRESS:
        res_desc = (update.comment or update.implementation_notes or "").strip()
        if not res_desc:
            raise ValidationError(
                "Resolving a BLOCKED action requires resolution notes in comment or implementation_notes."
            )
        blocker_resolve = (res_desc, acting.reviewer_id)
        next_blocker_summary = None

    next_progress = _compute_progress_for_transition(
        current_status,
        action.progress_percentage,
        target_status,
        update.progress_percentage,
    )
    next_exec, next_action_status = _map_execution_and_action_status(target_status)
    next_started = action.started_at or (
        now if target_status == RemediationStatus.IN_PROGRESS else None
    )
    next_expected = (
        update.expected_completion_date
        if update.expected_completion_date is not None
        else action.expected_completion_date
    )
    next_impl_notes = (
        update.implementation_notes.strip()
        if update.implementation_notes and update.implementation_notes.strip()
        else action.implementation_notes
    )

    if target_status == RemediationStatus.BLOCKED:
        event_type = "BLOCKER_REPORTED"
    elif current_status == RemediationStatus.BLOCKED and target_status == RemediationStatus.IN_PROGRESS:
        event_type = "BLOCKER_RESOLVED"
    elif target_status == RemediationStatus.CANCELLED:
        event_type = "CANCELLED"
    elif current_status == target_status:
        event_type = "PROGRESS_UPDATE"
    else:
        event_type = "STATUS_TRANSITION"

    event = RemediationEventCreate(
        entity_type=RemediationEntityType.ACTION,
        entity_id=action.id,
        action_id=action.id,
        finding_id=action.finding_id,
        event_type=event_type,
        previous_status=current_status.value,
        new_status=target_status.value,
        old_value=json.dumps(
            {
                "remediation_status": current_status.value,
                "progress_percentage": action.progress_percentage,
            },
            sort_keys=True,
        ),
        new_value=json.dumps(
            {
                "remediation_status": target_status.value,
                "progress_percentage": next_progress,
            },
            sort_keys=True,
        ),
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=(update.comment or update.blocker_reason or update.implementation_notes),
        created_at=now,
    )
    expected_ver = (
        update.expected_remediation_version
        if update.expected_remediation_version is not None
        else action.remediation_version
    )
    return rem_repo.update_action_remediation_atomic(
        action_id=action.id,
        finding_id=action.finding_id,
        expected_status=current_status,
        expected_remediation_version=expected_ver,
        new_status=target_status,
        new_execution_status=next_exec,
        new_action_status=next_action_status,
        progress_percentage=next_progress,
        started_at=next_started,
        expected_completion_date=next_expected,
        actual_completion_date=action.actual_completion_date,
        implementation_notes=next_impl_notes,
        blocker_summary=next_blocker_summary,
        closure_decision=action.closure_decision,
        closure_verification_summary=action.closure_verification_summary,
        closure_notes=action.closure_notes,
        closed_by=action.closed_by,
        closed_at=action.closed_at,
        event=event,
        blocker_insert=blocker_insert,
        blocker_resolve=blocker_resolve,
        sync_finding=True,
        db_path=db_path,
    )


def close_remediation_action(
    decision_req: ClosureDecision,
    *,
    reviewer: ReviewerIdentity | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Verify completion criteria & accepted evidence and record closure/rejection/reopen."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)

    if acting.reviewer_id != decision_req.reviewer_id:
        raise ValidationError("Reviewer identity mismatch on closure decision.")

    action, _ = ensure_action_remediation_eligible(decision_req.action_id, db_path=db_path)
    current_status = action.remediation_status
    outcome = decision_req.decision
    now = utc_now_iso()

    summary = decision_req.verification_summary.strip()
    closure_comment = decision_req.closure_comment.strip()
    if not summary or not closure_comment:
        raise ValidationError("verification_summary and closure_comment are required for closure decisions.")

    if outcome == ClosureOutcome.REOPENED:
        if current_status not in {RemediationStatus.COMPLETED, RemediationStatus.CANCELLED}:
            raise ValidationError("Only COMPLETED or CANCELLED actions can be reopened.")
        next_status = RemediationStatus.REWORK_REQUIRED
        next_progress = 50
        actual_date = None
        event_type = "REOPENED"
    elif outcome == ClosureOutcome.CLOSURE_REJECTED:
        if current_status not in {
            RemediationStatus.VERIFICATION_IN_PROGRESS,
            RemediationStatus.EVIDENCE_SUBMITTED,
        }:
            raise ValidationError(
                f"Cannot reject closure from state '{current_status.value}'."
            )
        next_status = RemediationStatus.REWORK_REQUIRED
        next_progress = 75
        actual_date = None
        event_type = "CLOSURE_REJECTED"
    elif outcome == ClosureOutcome.CLOSED_VERIFIED:
        if current_status != RemediationStatus.VERIFICATION_IN_PROGRESS:
            raise ValidationError(
                f"Action must be in VERIFICATION_IN_PROGRESS before verified closure (found '{current_status.value}')."
            )
        if action.progress_percentage != 100:
            raise ValidationError(
                "Implementation must be reported 100% complete before closure verification."
            )
        criteria = action.approved_verification_criteria or action.verification_criteria
        if not criteria or not criteria.strip():
            raise ValidationError(
                "Cannot close action without defined verification criteria."
            )
        if not decision_req.actual_completion_date:
            raise ValidationError(
                "actual_completion_date is required to close a verified remediation action."
            )

        linked_ev = rem_evidence_repo.get_evidence_for_action(action.id, db_path=db_path)
        if not linked_ev:
            raise ValidationError(
                "Cannot close action: no supporting evidence has been submitted."
            )
        pending_or_incomplete = [
            ev
            for ev in linked_ev
            if ev.evidence_status
            in {
                RemediationEvidenceStatus.SUBMITTED,
                RemediationEvidenceStatus.UNDER_REVIEW,
                RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
            }
        ]
        if pending_or_incomplete:
            raise ValidationError(
                "Cannot close action while submitted evidence remains unverified or requires additional evidence."
            )
        accepted = [
            ev for ev in linked_ev if ev.evidence_status == RemediationEvidenceStatus.ACCEPTED
        ]
        if not accepted:
            raise ValidationError(
                "Cannot close action: at least one ACCEPTED evidence item is required."
            )
        accepted_ids = {ev.id for ev in accepted}
        if not decision_req.accepted_evidence_ids:
            raise ValidationError(
                "accepted_evidence_ids must list the verified evidence supporting closure."
            )
        for req_ev_id in decision_req.accepted_evidence_ids:
            if req_ev_id not in accepted_ids:
                raise ValidationError(
                    f"Referenced evidence '{req_ev_id}' is not an ACCEPTED evidence item for this action."
                )

        next_status = RemediationStatus.COMPLETED
        next_progress = 100
        actual_date = decision_req.actual_completion_date
        event_type = "CLOSURE_VERIFIED"
    else:
        raise ValidationError(f"Unsupported closure outcome '{outcome}'.")

    next_exec, next_action_status = _map_execution_and_action_status(next_status)
    event = RemediationEventCreate(
        entity_type=RemediationEntityType.ACTION,
        entity_id=action.id,
        action_id=action.id,
        finding_id=action.finding_id,
        event_type=event_type,
        previous_status=current_status.value,
        new_status=next_status.value,
        old_value=json.dumps(
            {
                "remediation_status": current_status.value,
                "closure_decision": action.closure_decision.value if action.closure_decision else None,
            },
            sort_keys=True,
        ),
        new_value=json.dumps(
            {
                "remediation_status": next_status.value,
                "closure_decision": outcome.value,
                "actual_completion_date": actual_date,
                "accepted_evidence_ids": decision_req.accepted_evidence_ids,
            },
            sort_keys=True,
        ),
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=closure_comment,
        created_at=now,
    )
    expected_ver = (
        decision_req.expected_remediation_version
        if decision_req.expected_remediation_version is not None
        else action.remediation_version
    )
    return rem_repo.update_action_remediation_atomic(
        action_id=action.id,
        finding_id=action.finding_id,
        expected_status=current_status,
        expected_remediation_version=expected_ver,
        new_status=next_status,
        new_execution_status=next_exec,
        new_action_status=next_action_status,
        progress_percentage=next_progress,
        started_at=action.started_at or now,
        expected_completion_date=action.expected_completion_date,
        actual_completion_date=actual_date,
        implementation_notes=action.implementation_notes,
        blocker_summary=action.blocker_summary,
        closure_decision=outcome,
        closure_verification_summary=summary,
        closure_notes=closure_comment,
        closed_by=acting.reviewer_id if outcome == ClosureOutcome.CLOSED_VERIFIED else None,
        closed_at=now if outcome == ClosureOutcome.CLOSED_VERIFIED else None,
        event=event,
        sync_finding=True,
        db_path=db_path,
    )


def attach_and_verify_policy_amendment(
    *,
    action_id: str,
    amendment_id: str,
    updated_policy_document_id: str,
    verified: bool,
    verification_notes: str,
    reviewer: ReviewerIdentity | None = None,
    expected_remediation_version: int | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Link an updated policy version to an approved policy amendment draft without overwriting originals."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)
    action, _ = ensure_action_remediation_eligible(action_id, db_path=db_path)

    amendment = amendment_repo.get_amendment_by_id(amendment_id, db_path=db_path)
    if amendment is None:
        raise DatabaseError(f"Policy amendment draft '{amendment_id}' was not found.")
    if amendment.review_state != AmendmentReviewState.APPROVED:
        raise ValidationError(
            "Only Stage 9-approved policy amendment drafts can be verified during remediation."
        )
    if amendment.finding_id != action.finding_id:
        raise ValidationError(
            "Policy amendment draft does not belong to the same finding as this action."
        )

    new_policy = policy_repo.get_policy_by_id(updated_policy_document_id, db_path=db_path)
    if new_policy is None:
        raise DatabaseError(
            f"Updated policy document record '{updated_policy_document_id}' was not found."
        )
    if amendment.target_policy_id and new_policy.id == amendment.target_policy_id:
        raise ValidationError(
            "Updated policy document must be a new preserved version rather than overwriting the original target_policy_id."
        )
    if not verification_notes.strip():
        raise ValidationError("Verification notes are required when linking an updated policy version.")

    now = utc_now_iso()
    event = RemediationEventCreate(
        entity_type=RemediationEntityType.POLICY_AMENDMENT_LINK,
        entity_id=amendment.id,
        action_id=action.id,
        finding_id=action.finding_id,
        event_type="POLICY_AMENDMENT_VERIFIED" if verified else "POLICY_AMENDMENT_LINKED",
        new_value=json.dumps(
            {
                "amendment_id": amendment.id,
                "original_policy_id": amendment.target_policy_id,
                "updated_policy_document_id": new_policy.id,
                "updated_policy_version": new_policy.version_number,
                "updated_policy_hash": new_policy.file_hash,
                "verified": verified,
            },
            sort_keys=True,
        ),
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=verification_notes.strip(),
        created_at=now,
    )
    expected_ver = (
        expected_remediation_version
        if expected_remediation_version is not None
        else action.remediation_version
    )
    return rem_repo.link_policy_amendment_verification_atomic(
        action_id=action.id,
        expected_remediation_version=expected_ver,
        linked_amendment_id=amendment.id,
        updated_policy_document_id=new_policy.id,
        amendment_verified_by=acting.reviewer_id if verified else None,
        amendment_verified_at=now if verified else None,
        amendment_verification_notes=verification_notes.strip(),
        event=event,
        db_path=db_path,
    )


def get_remediation_dashboard_metrics(
    *,
    reference_date: date | str | None = None,
    db_path: Path | None = None,
) -> RemediationDashboardMetrics:
    """Compute separate metrics for approved actions, deadlines, and submitted evidence."""
    approved_actions = get_eligible_remediation_actions(db_path=db_path)
    all_evidence = rem_evidence_repo.get_all_evidence(db_path=db_path)

    status_counts = {s.value: 0 for s in RemediationStatus}
    overdue = 0
    due_soon = 0
    on_track = 0

    for action in approved_actions:
        st_key = action.remediation_status.value
        status_counts[st_key] = status_counts.get(st_key, 0) + 1
        if action.remediation_status not in {
            RemediationStatus.COMPLETED,
            RemediationStatus.CANCELLED,
        }:
            assessment = evaluate_due_date_status(action, reference_date=reference_date)
            if assessment.is_overdue:
                overdue += 1
            elif assessment.is_due_soon:
                due_soon += 1
            else:
                on_track += 1

    ev_counts = {s.value: 0 for s in RemediationEvidenceStatus}
    for ev in all_evidence:
        ev_counts[ev.evidence_status.value] = ev_counts.get(ev.evidence_status.value, 0) + 1

    return RemediationDashboardMetrics(
        total_approved_actions=len(approved_actions),
        status_counts=status_counts,
        overdue_count=overdue,
        due_soon_count=due_soon,
        on_track_count=on_track,
        evidence_counts=ev_counts,
    )


__all__ = [
    "DueDateAssessment",
    "RemediationDashboardMetrics",
    "assign_remediation_action",
    "attach_and_verify_policy_amendment",
    "close_remediation_action",
    "ensure_action_remediation_eligible",
    "evaluate_due_date_status",
    "get_eligible_remediation_actions",
    "get_remediation_dashboard_metrics",
    "update_remediation_due_date",
    "update_remediation_progress",
]
