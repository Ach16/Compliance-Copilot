"""Repository for corrective action plans with versioning and approved-field protection (Stage 8)."""

from __future__ import annotations

import json
from pathlib import Path

from database.db import database_connection, transaction
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionCreate,
    ActionRecord,
    ActionReviewState,
    ActionStatus,
    DueDateType,
    ExecutionStatus,
    ReviewEventCreate,
    ReviewEventRecord,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ReviewConflictError


def _action_row_tuple(data: ActionCreate, now: str) -> tuple:
    return (
        data.id,
        data.finding_id,
        data.action_title,
        data.action_description,
        data.action_reason,
        data.remediation_type.value if data.remediation_type else None,
        data.department,
        data.owner_role,
        data.assigned_owner,
        data.priority,
        data.regulatory_deadline,
        data.suggested_due_date,
        data.approved_due_date,
        data.due_date_basis,
        json.dumps(data.dependencies),
        data.verification_criteria,
        json.dumps(data.source_obligation_ids),
        json.dumps(data.source_policy_ids),
        data.action_status.value,
        data.generation_status.value,
        data.manual_review_reason,
        data.generation_summary,
        json.dumps(data.assumptions),
        data.draft_amendment,
        data.approved_amendment,
        data.generation_version,
        int(data.is_current),
        data.idempotency_key,
        data.created_by_stage,
        now,
        now,
    )


_INSERT_ACTION_SQL = """
INSERT INTO actions (
    id, finding_id, action_title, action_description, action_reason,
    remediation_type, department, owner_role, assigned_owner, priority,
    regulatory_deadline, suggested_due_date, approved_due_date, due_date_basis,
    dependencies, verification_criteria, source_obligation_ids, source_policy_ids,
    action_status, generation_status, manual_review_reason, generation_summary,
    assumptions, draft_amendment, approved_amendment, generation_version,
    is_current, idempotency_key, created_by_stage, created_at, updated_at
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
);
"""


def insert_action(data: ActionCreate, db_path: Path | None = None) -> ActionRecord:
    """Insert a corrective action draft linked to a compliance finding."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(_INSERT_ACTION_SQL, _action_row_tuple(data, now))
    record = get_action_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def insert_actions_bulk(
    items: list[ActionCreate], db_path: Path | None = None
) -> list[ActionRecord]:
    """Atomically insert multiple corrective actions for a finding."""
    if not items:
        return []
    now = utc_now_iso()
    rows = [_action_row_tuple(item, now) for item in items]
    with transaction(db_path) as conn:
        conn.executemany(_INSERT_ACTION_SQL, rows)
    inserted_ids = [i.id for i in items]
    placeholders = ", ".join("?" for _ in inserted_ids)
    with database_connection(db_path) as conn:
        fetched = conn.execute(
            f"SELECT * FROM actions WHERE id IN ({placeholders});",
            tuple(inserted_ids),
        ).fetchall()
    by_id = {row["id"]: ActionRecord.model_validate(dict(row)) for row in fetched}
    return [by_id[aid] for aid in inserted_ids if aid in by_id]


def get_action_by_id(action_id: str, db_path: Path | None = None) -> ActionRecord | None:
    """Retrieve a single action record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM actions WHERE id = ?;", (action_id,)).fetchone()
    return ActionRecord.model_validate(dict(row)) if row else None


def get_actions_by_finding(
    finding_id: str,
    *,
    current_only: bool = False,
    db_path: Path | None = None,
) -> list[ActionRecord]:
    """Retrieve corrective actions associated with a finding."""
    extra_filter = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM actions
            WHERE finding_id = ? {extra_filter}
            ORDER BY is_current DESC, created_at ASC;
            """,
            (finding_id,),
        ).fetchall()
    return [ActionRecord.model_validate(dict(row)) for row in rows]


def get_actions_by_document(
    document_id: str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[ActionRecord]:
    """Retrieve corrective actions linked to findings for a regulatory document."""
    extra_filter = "AND a.is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT a.*
            FROM actions AS a
            INNER JOIN findings AS f ON a.finding_id = f.id
            INNER JOIN obligations AS o ON f.obligation_id = o.id
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE c.document_id = ? {extra_filter}
            ORDER BY f.review_priority DESC, a.created_at ASC;
            """,
            (document_id,),
        ).fetchall()
    return [ActionRecord.model_validate(dict(row)) for row in rows]


def get_all_actions(
    *, current_only: bool = False, db_path: Path | None = None
) -> list[ActionRecord]:
    """Retrieve all actions ordered by creation time descending."""
    where_sql = "WHERE is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM actions {where_sql} ORDER BY created_at DESC;"
        ).fetchall()
    return [ActionRecord.model_validate(dict(row)) for row in rows]


def mark_actions_historical(
    finding_id: str,
    *,
    generation_version: str | None = None,
    db_path: Path | None = None,
) -> int:
    """Mark unapproved draft actions for a finding as historical, preserving approved fields/records."""
    now = utc_now_iso()
    params: list[object] = [now, finding_id]
    version_sql = ""
    if generation_version:
        version_sql = "AND generation_version = ?"
        params.append(generation_version)

    with transaction(db_path) as conn:
        cursor = conn.execute(
            f"""
            UPDATE actions
            SET is_current = 0, updated_at = ?
            WHERE finding_id = ?
              AND is_current = 1
              AND approved_due_date IS NULL
              AND approved_amendment IS NULL
              AND approved_action_description IS NULL
              AND action_status IN ('Draft', 'Rejected')
              AND review_state IN ('PENDING_REVIEW', 'Pending Review', 'REJECTED', 'Rejected')
              {version_sql};
            """,
            tuple(params),
        )
        return cursor.rowcount


def get_actions_by_review_state(
    review_state: ActionReviewState | str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[ActionRecord]:
    """Retrieve corrective actions filtered by Stage 9 review state."""
    validated_state = ActionReviewState(review_state)
    current_sql = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM actions
            WHERE review_state = ? {current_sql}
            ORDER BY created_at DESC;
            """,
            (validated_state.value,),
        ).fetchall()
    return [ActionRecord.model_validate(dict(row)) for row in rows]


def update_action_review_atomic(
    *,
    action_id: str,
    expected_review_state: ActionReviewState,
    expected_review_version: int,
    new_review_state: ActionReviewState,
    new_action_status: ActionStatus,
    new_execution_status: ExecutionStatus,
    reviewed_by: str,
    review_comment: str | None,
    approved_action_title: str | None,
    approved_action_description: str | None,
    approved_department: str | None,
    approved_owner_role: str | None,
    approved_due_date: str | None,
    approved_due_date_type: DueDateType | None,
    approved_verification_criteria: str | None,
    audit_event: ReviewEventCreate,
    reviewed_at: str | None = None,
    db_path: Path | None = None,
) -> tuple[ActionRecord, ReviewEventRecord]:
    """Atomically update action review/approved fields (preserving AI suggestions) and log audit."""
    now = reviewed_at or utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE actions
            SET review_state = ?,
                review_version = review_version + 1,
                action_status = ?,
                execution_status = ?,
                approved_action_title = ?,
                approved_action_description = ?,
                approved_department = ?,
                approved_owner_role = ?,
                approved_due_date = ?,
                approved_due_date_type = ?,
                approved_verification_criteria = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                review_comment = ?,
                updated_at = ?
            WHERE id = ?
              AND review_state = ?
              AND review_version = ?;
            """,
            (
                new_review_state.value,
                new_action_status.value,
                new_execution_status.value,
                approved_action_title,
                approved_action_description,
                approved_department,
                approved_owner_role,
                approved_due_date,
                approved_due_date_type.value if approved_due_date_type else None,
                approved_verification_criteria,
                reviewed_by,
                now,
                review_comment,
                now,
                action_id,
                expected_review_state.value,
                expected_review_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT review_state, review_version FROM actions WHERE id = ?;",
                (action_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Action '{action_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent review conflict on action '{action_id}': "
                f"expected state='{expected_review_state.value}' v{expected_review_version}, "
                f"found state='{existing['review_state']}' v{existing['review_version']}."
            )

        event_record = review_repo.record_review_event_in_conn(conn, audit_event)
        updated_row = conn.execute(
            "SELECT * FROM actions WHERE id = ?;",
            (action_id,),
        ).fetchone()
        if updated_row is None:
            raise DatabaseError(f"Updated action '{action_id}' could not be reloaded.")
        return ActionRecord.model_validate(dict(updated_row)), event_record
