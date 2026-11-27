"""Repository for Stage 10 remediation tracking, assignment, blockers, due dates, and closure."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from database.db import database_connection, transaction
from database.repositories import remediation_events as rem_event_repo
from database.schemas import (
    ActionRecord,
    ActionStatus,
    ClosureOutcome,
    ExecutionStatus,
    FindingRemediationStatus,
    RemediationBlockerRecord,
    RemediationEntityType,
    RemediationEventCreate,
    RemediationEventRecord,
    RemediationStatus,
    generate_uuid,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ReviewConflictError


def get_approved_actions_for_remediation(db_path: Path | None = None) -> list[ActionRecord]:
    """Retrieve all current Stage 9-approved corrective actions eligible for remediation tracking."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM actions
            WHERE is_current = 1
              AND review_state IN ('APPROVED', 'Approved')
            ORDER BY created_at DESC;
            """
        ).fetchall()
    return [ActionRecord.model_validate(dict(row)) for row in rows]


def get_blockers_for_action(
    action_id: str,
    db_path: Path | None = None,
) -> list[RemediationBlockerRecord]:
    """Retrieve full blocker history for a corrective action."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM remediation_blockers
            WHERE action_id = ?
            ORDER BY created_at DESC;
            """,
            (action_id,),
        ).fetchall()
    return [RemediationBlockerRecord.model_validate(dict(row)) for row in rows]


def assign_action_atomic(
    *,
    action_id: str,
    expected_assignment_version: int,
    assigned_department: str | None,
    assigned_role: str | None,
    assigned_owner: str | None,
    assigned_display_name: str | None,
    assigned_by: str,
    assignment_notes: str | None,
    event: RemediationEventCreate,
    assigned_at: str | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Atomically assign or reassign an approved action with optimistic concurrency check."""
    now = assigned_at or utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE actions
            SET assigned_department = ?,
                assigned_role = ?,
                assigned_owner = ?,
                assigned_display_name = ?,
                assigned_by = ?,
                assigned_at = ?,
                assignment_notes = ?,
                assignment_version = assignment_version + 1,
                updated_at = ?
            WHERE id = ?
              AND assignment_version = ?;
            """,
            (
                assigned_department,
                assigned_role,
                assigned_owner,
                assigned_display_name,
                assigned_by,
                now,
                assignment_notes,
                now,
                action_id,
                expected_assignment_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT assignment_version FROM actions WHERE id = ?;",
                (action_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Action '{action_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent assignment conflict on action '{action_id}': "
                f"expected assignment_version={expected_assignment_version}, "
                f"found {existing['assignment_version']}."
            )

        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute("SELECT * FROM actions WHERE id = ?;", (action_id,)).fetchone()
        assert row is not None
        return ActionRecord.model_validate(dict(row)), ev_record


def update_remediation_due_date_atomic(
    *,
    action_id: str,
    expected_remediation_version: int,
    new_due_date: str,
    reason: str,
    event: RemediationEventCreate,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Atomically set/update remediation_due_date while keeping regulatory/suggested/approved dates intact."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE actions
            SET remediation_due_date = ?,
                due_date_change_reason = ?,
                remediation_version = remediation_version + 1,
                updated_at = ?
            WHERE id = ?
              AND remediation_version = ?;
            """,
            (new_due_date, reason, now, action_id, expected_remediation_version),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT remediation_version FROM actions WHERE id = ?;",
                (action_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Action '{action_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent remediation conflict on action '{action_id}': "
                f"expected remediation_version={expected_remediation_version}, "
                f"found {existing['remediation_version']}."
            )

        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute("SELECT * FROM actions WHERE id = ?;", (action_id,)).fetchone()
        assert row is not None
        return ActionRecord.model_validate(dict(row)), ev_record


def _sync_finding_remediation_status_in_conn(
    conn: sqlite3.Connection,
    *,
    finding_id: str,
    actor_id: str,
    actor_display_name: str | None,
    is_demo_identity: bool,
    now: str,
) -> None:
    """Recompute and persist finding-level remediation status inside the open transaction."""
    finding_row = conn.execute(
        "SELECT remediation_status FROM findings WHERE id = ?;",
        (finding_id,),
    ).fetchone()
    if finding_row is None:
        return
    prev_finding_rem = str(finding_row["remediation_status"])

    action_rows = conn.execute(
        """
        SELECT remediation_status, review_state
        FROM actions
        WHERE finding_id = ?
          AND is_current = 1
          AND review_state IN ('APPROVED', 'Approved');
        """,
        (finding_id,),
    ).fetchall()
    if not action_rows:
        return

    statuses = [str(r["remediation_status"]) for r in action_rows]
    if all(s == RemediationStatus.CANCELLED.value for s in statuses):
        new_finding_rem = FindingRemediationStatus.CANCELLED.value
    elif any(s == RemediationStatus.COMPLETED.value for s in statuses) and all(
        s in {RemediationStatus.COMPLETED.value, RemediationStatus.CANCELLED.value} for s in statuses
    ):
        # Cancelled actions do not count as completed by themselves unless paired with completed work;
        # require at least one COMPLETED action and zero open/uncompleted actions.
        new_finding_rem = FindingRemediationStatus.REMEDIATION_COMPLETED.value
    elif any(s != RemediationStatus.NOT_STARTED.value for s in statuses):
        new_finding_rem = FindingRemediationStatus.IN_PROGRESS.value
    else:
        new_finding_rem = FindingRemediationStatus.NOT_STARTED.value

    if new_finding_rem != prev_finding_rem:
        conn.execute(
            """
            UPDATE findings
            SET remediation_status = ?, updated_at = ?
            WHERE id = ?;
            """,
            (new_finding_rem, now, finding_id),
        )
        rem_event_repo.record_remediation_event_in_conn(
            conn,
            RemediationEventCreate(
                id=generate_uuid(),
                entity_type=RemediationEntityType.FINDING,
                entity_id=finding_id,
                finding_id=finding_id,
                event_type="FINDING_REMEDIATION_UPDATED",
                previous_status=prev_finding_rem,
                new_status=new_finding_rem,
                actor_id=actor_id,
                actor_display_name=actor_display_name,
                is_demo_identity=is_demo_identity,
                comment="Recalculated finding remediation posture from linked approved actions.",
                created_at=now,
            ),
        )


def update_action_remediation_atomic(
    *,
    action_id: str,
    finding_id: str,
    expected_status: RemediationStatus,
    expected_remediation_version: int,
    new_status: RemediationStatus,
    new_execution_status: ExecutionStatus,
    new_action_status: ActionStatus,
    progress_percentage: int,
    started_at: str | None,
    expected_completion_date: str | None,
    actual_completion_date: str | None,
    implementation_notes: str | None,
    blocker_summary: str | None,
    closure_decision: ClosureOutcome | None,
    closure_verification_summary: str | None,
    closure_notes: str | None,
    closed_by: str | None,
    closed_at: str | None,
    event: RemediationEventCreate,
    blocker_insert: tuple[str, str, str, str | None, str] | None = None,
    blocker_resolve: tuple[str, str] | None = None,
    sync_finding: bool = True,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Atomically update action remediation status, blocker history, finding status, and audit."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE actions
            SET remediation_status = ?,
                execution_status = ?,
                action_status = ?,
                progress_percentage = ?,
                started_at = ?,
                expected_completion_date = ?,
                actual_completion_date = ?,
                last_progress_update = ?,
                implementation_notes = ?,
                blocker_summary = ?,
                closure_decision = ?,
                closure_verification_summary = ?,
                closure_notes = ?,
                closed_by = ?,
                closed_at = ?,
                remediation_version = remediation_version + 1,
                updated_at = ?
            WHERE id = ?
              AND remediation_status = ?
              AND remediation_version = ?;
            """,
            (
                new_status.value,
                new_execution_status.value,
                new_action_status.value,
                progress_percentage,
                started_at,
                expected_completion_date,
                actual_completion_date,
                now,
                implementation_notes,
                blocker_summary,
                closure_decision.value if closure_decision else None,
                closure_verification_summary,
                closure_notes,
                closed_by,
                closed_at,
                now,
                action_id,
                expected_status.value,
                expected_remediation_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT remediation_status, remediation_version FROM actions WHERE id = ?;",
                (action_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Action '{action_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent remediation conflict on action '{action_id}': "
                f"expected status='{expected_status.value}' v{expected_remediation_version}, "
                f"found status='{existing['remediation_status']}' v{existing['remediation_version']}."
            )

        if blocker_insert is not None:
            b_desc, b_reason, b_ident, b_exp, b_actor = blocker_insert
            conn.execute(
                """
                INSERT INTO remediation_blockers (
                    id, action_id, blocker_description, blocker_reason,
                    identified_at, expected_resolution_date, is_resolved,
                    created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?);
                """,
                (generate_uuid(), action_id, b_desc, b_reason, b_ident, b_exp, b_actor, now),
            )

        if blocker_resolve is not None:
            res_desc, res_actor = blocker_resolve
            conn.execute(
                """
                UPDATE remediation_blockers
                SET is_resolved = 1,
                    resolution_description = ?,
                    resolved_by = ?,
                    resolved_at = ?
                WHERE action_id = ?
                  AND is_resolved = 0;
                """,
                (res_desc, res_actor, now, action_id),
            )

        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        if sync_finding:
            _sync_finding_remediation_status_in_conn(
                conn,
                finding_id=finding_id,
                actor_id=event.actor_id,
                actor_display_name=event.actor_display_name,
                is_demo_identity=event.is_demo_identity,
                now=now,
            )

        row = conn.execute("SELECT * FROM actions WHERE id = ?;", (action_id,)).fetchone()
        assert row is not None
        return ActionRecord.model_validate(dict(row)), ev_record


def link_policy_amendment_verification_atomic(
    *,
    action_id: str,
    expected_remediation_version: int,
    linked_amendment_id: str,
    updated_policy_document_id: str,
    amendment_verified_by: str | None,
    amendment_verified_at: str | None,
    amendment_verification_notes: str | None,
    event: RemediationEventCreate,
    db_path: Path | None = None,
) -> tuple[ActionRecord, RemediationEventRecord]:
    """Atomically attach/verify an updated policy version linked to an approved amendment draft."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE actions
            SET linked_amendment_id = ?,
                updated_policy_document_id = ?,
                amendment_verified_by = ?,
                amendment_verified_at = ?,
                amendment_verification_notes = ?,
                remediation_version = remediation_version + 1,
                updated_at = ?
            WHERE id = ?
              AND remediation_version = ?;
            """,
            (
                linked_amendment_id,
                updated_policy_document_id,
                amendment_verified_by,
                amendment_verified_at,
                amendment_verification_notes,
                now,
                action_id,
                expected_remediation_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT remediation_version FROM actions WHERE id = ?;",
                (action_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Action '{action_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent remediation conflict on action '{action_id}': "
                f"expected remediation_version={expected_remediation_version}, "
                f"found {existing['remediation_version']}."
            )

        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute("SELECT * FROM actions WHERE id = ?;", (action_id,)).fetchone()
        assert row is not None
        return ActionRecord.model_validate(dict(row)), ev_record
