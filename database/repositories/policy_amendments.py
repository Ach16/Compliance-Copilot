"""Repository for Stage 8 policy amendment drafts with history preservation."""

from __future__ import annotations

import json
from pathlib import Path

from database.db import database_connection, transaction
from database.repositories import reviews as review_repo
from database.schemas import (
    AmendmentReviewState,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentDraftRecord,
    ReviewEventCreate,
    ReviewEventRecord,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ReviewConflictError

_INSERT_AMENDMENT_SQL = """
INSERT INTO policy_amendment_drafts (
    id, finding_id, action_id, target_policy_id, amendment_title,
    amendment_type, target_section, existing_wording, proposed_wording,
    amendment_rationale, regulatory_reference, evidence_references,
    assumptions, review_notes, generation_status, generation_version,
    is_current, idempotency_key, created_at, updated_at
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
);
"""


def _amendment_tuple(data: PolicyAmendmentDraftCreate, now: str) -> tuple:
    return (
        data.id,
        data.finding_id,
        data.action_id,
        data.target_policy_id,
        data.amendment_title,
        data.amendment_type.value,
        data.target_section,
        data.existing_wording,
        data.proposed_wording,
        data.amendment_rationale,
        data.regulatory_reference,
        json.dumps(data.evidence_references),
        json.dumps(data.assumptions),
        data.review_notes,
        data.generation_status.value,
        data.generation_version,
        int(data.is_current),
        data.idempotency_key,
        now,
        now,
    )


def insert_amendment_draft(
    data: PolicyAmendmentDraftCreate, db_path: Path | None = None
) -> PolicyAmendmentDraftRecord:
    """Insert a draft policy amendment linked to a finding and optional target policy."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(_INSERT_AMENDMENT_SQL, _amendment_tuple(data, now))
    record = get_amendment_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def insert_amendment_drafts_bulk(
    items: list[PolicyAmendmentDraftCreate], db_path: Path | None = None
) -> list[PolicyAmendmentDraftRecord]:
    """Atomically insert multiple policy amendment drafts."""
    if not items:
        return []
    now = utc_now_iso()
    rows = [_amendment_tuple(item, now) for item in items]
    with transaction(db_path) as conn:
        conn.executemany(_INSERT_AMENDMENT_SQL, rows)
    ids = [i.id for i in items]
    placeholders = ", ".join("?" for _ in ids)
    with database_connection(db_path) as conn:
        fetched = conn.execute(
            f"SELECT * FROM policy_amendment_drafts WHERE id IN ({placeholders});",
            tuple(ids),
        ).fetchall()
    by_id = {row["id"]: PolicyAmendmentDraftRecord.model_validate(dict(row)) for row in fetched}
    return [by_id[aid] for aid in ids if aid in by_id]


def get_amendment_by_id(
    amendment_id: str, db_path: Path | None = None
) -> PolicyAmendmentDraftRecord | None:
    """Retrieve a single policy amendment draft by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM policy_amendment_drafts WHERE id = ?;", (amendment_id,)
        ).fetchone()
    return PolicyAmendmentDraftRecord.model_validate(dict(row)) if row else None


def get_amendments_by_finding(
    finding_id: str,
    *,
    current_only: bool = False,
    db_path: Path | None = None,
) -> list[PolicyAmendmentDraftRecord]:
    """Retrieve policy amendment drafts associated with a finding."""
    extra_filter = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM policy_amendment_drafts
            WHERE finding_id = ? {extra_filter}
            ORDER BY is_current DESC, created_at ASC;
            """,
            (finding_id,),
        ).fetchall()
    return [PolicyAmendmentDraftRecord.model_validate(dict(row)) for row in rows]


def get_amendments_by_document(
    document_id: str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[PolicyAmendmentDraftRecord]:
    """Retrieve policy amendment drafts linked to findings for a regulatory document."""
    extra_filter = "AND d.is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT d.*
            FROM policy_amendment_drafts AS d
            INNER JOIN findings AS f ON d.finding_id = f.id
            INNER JOIN obligations AS o ON f.obligation_id = o.id
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE c.document_id = ? {extra_filter}
            ORDER BY f.review_priority DESC, d.created_at ASC;
            """,
            (document_id,),
        ).fetchall()
    return [PolicyAmendmentDraftRecord.model_validate(dict(row)) for row in rows]


def mark_amendments_historical(
    finding_id: str,
    *,
    generation_version: str | None = None,
    db_path: Path | None = None,
) -> int:
    """Mark prior amendment drafts for a finding as historical without deleting history."""
    now = utc_now_iso()
    params: list[object] = [now, finding_id]
    version_sql = ""
    if generation_version:
        version_sql = "AND generation_version = ?"
        params.append(generation_version)
    with transaction(db_path) as conn:
        cursor = conn.execute(
            f"""
            UPDATE policy_amendment_drafts
            SET is_current = 0, updated_at = ?
            WHERE finding_id = ?
              AND is_current = 1
              AND review_state NOT IN ('APPROVED', 'Approved', 'IN_REVIEW', 'In Review')
              {version_sql};
            """,
            tuple(params),
        )
        return cursor.rowcount


def get_all_amendments(
    *, current_only: bool = True, db_path: Path | None = None
) -> list[PolicyAmendmentDraftRecord]:
    """Retrieve policy amendment drafts ordered by creation time descending."""
    where_sql = "WHERE is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM policy_amendment_drafts {where_sql} ORDER BY created_at DESC;"
        ).fetchall()
    return [PolicyAmendmentDraftRecord.model_validate(dict(row)) for row in rows]


def get_amendments_by_review_state(
    review_state: AmendmentReviewState | str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[PolicyAmendmentDraftRecord]:
    """Retrieve policy amendment drafts filtered by Stage 9 review state."""
    validated_state = AmendmentReviewState(review_state)
    current_sql = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM policy_amendment_drafts
            WHERE review_state = ? {current_sql}
            ORDER BY created_at DESC;
            """,
            (validated_state.value,),
        ).fetchall()
    return [PolicyAmendmentDraftRecord.model_validate(dict(row)) for row in rows]


def update_amendment_review_atomic(
    *,
    amendment_id: str,
    expected_review_state: AmendmentReviewState,
    expected_review_version: int,
    new_review_state: AmendmentReviewState,
    reviewed_by: str,
    reviewer_comments: str | None,
    approved_amendment_title: str | None,
    approved_target_section: str | None,
    approved_wording: str | None,
    audit_event: ReviewEventCreate,
    reviewed_at: str | None = None,
    db_path: Path | None = None,
) -> tuple[PolicyAmendmentDraftRecord, ReviewEventRecord]:
    """Atomically update policy amendment review/approved fields and append audit event."""
    now = reviewed_at or utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE policy_amendment_drafts
            SET review_state = ?,
                review_version = review_version + 1,
                approved_amendment_title = ?,
                approved_target_section = ?,
                approved_wording = ?,
                reviewer_comments = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                updated_at = ?
            WHERE id = ?
              AND review_state = ?
              AND review_version = ?;
            """,
            (
                new_review_state.value,
                approved_amendment_title,
                approved_target_section,
                approved_wording,
                reviewer_comments,
                reviewed_by,
                now,
                now,
                amendment_id,
                expected_review_state.value,
                expected_review_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT review_state, review_version FROM policy_amendment_drafts WHERE id = ?;",
                (amendment_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Policy amendment draft '{amendment_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent review conflict on policy amendment '{amendment_id}': "
                f"expected state='{expected_review_state.value}' v{expected_review_version}, "
                f"found state='{existing['review_state']}' v{existing['review_version']}."
            )

        event_record = review_repo.record_review_event_in_conn(conn, audit_event)
        updated_row = conn.execute(
            "SELECT * FROM policy_amendment_drafts WHERE id = ?;",
            (amendment_id,),
        ).fetchone()
        if updated_row is None:
            raise DatabaseError(
                f"Updated policy amendment draft '{amendment_id}' could not be reloaded."
            )
        return PolicyAmendmentDraftRecord.model_validate(dict(updated_row)), event_record
