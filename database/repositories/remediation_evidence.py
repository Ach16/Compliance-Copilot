"""Repository for Stage 10 remediation evidence files, multi-action links, and verification."""

from __future__ import annotations

from pathlib import Path

from database.db import database_connection, transaction
from database.repositories import remediation_events as rem_event_repo
from database.schemas import (
    EvidenceActionLinkRecord,
    RemediationEvidenceStatus,
    RemediationEntityType,
    RemediationEventCreate,
    RemediationEventRecord,
    RemediationEvidenceCreate,
    RemediationEvidenceRecord,
    generate_uuid,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ReviewConflictError


def insert_evidence_with_event(
    data: RemediationEvidenceCreate,
    event: RemediationEventCreate,
    *,
    db_path: Path | None = None,
) -> tuple[RemediationEvidenceRecord, RemediationEventRecord]:
    """Atomically insert evidence metadata, its primary action link, and audit event."""
    now = utc_now_iso()
    link_id = generate_uuid()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO remediation_evidence (
                id, action_id, finding_id, linked_amendment_id, linked_policy_id,
                evidence_type, title, description, original_file_name, stored_file_name,
                file_path, file_hash, mime_type, file_size, submitted_by, submitted_at,
                evidence_status, verification_notes, verified_by, verified_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.action_id,
                data.finding_id,
                data.linked_amendment_id,
                data.linked_policy_id,
                data.evidence_type.value,
                data.title,
                data.description,
                data.original_file_name,
                data.stored_file_name,
                data.file_path,
                data.file_hash,
                data.mime_type,
                data.file_size,
                data.submitted_by,
                data.submitted_at,
                data.evidence_status.value,
                None,
                None,
                None,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO evidence_action_links (
                id, evidence_id, action_id, relationship_description, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                link_id,
                data.id,
                data.action_id,
                "Primary action submission",
                data.submitted_by,
                now,
            ),
        )
        event_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute(
            "SELECT * FROM remediation_evidence WHERE id = ?;",
            (data.id,),
        ).fetchone()
        if row is None:
            raise DatabaseError(f"Inserted evidence '{data.id}' could not be reloaded.")
        return RemediationEvidenceRecord.model_validate(dict(row)), event_record


def find_evidence_by_hash(
    file_hash: str,
    db_path: Path | None = None,
) -> RemediationEvidenceRecord | None:
    """Look up an existing evidence record by its SHA-256 checksum."""
    cleaned = file_hash.strip()
    if not cleaned:
        return None
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM remediation_evidence WHERE file_hash = ?;",
            (cleaned,),
        ).fetchone()
    return RemediationEvidenceRecord.model_validate(dict(row)) if row else None


def get_evidence_by_id(
    evidence_id: str,
    db_path: Path | None = None,
) -> RemediationEvidenceRecord | None:
    """Retrieve a remediation evidence record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM remediation_evidence WHERE id = ?;",
            (evidence_id,),
        ).fetchone()
    return RemediationEvidenceRecord.model_validate(dict(row)) if row else None


def get_evidence_for_action(
    action_id: str,
    db_path: Path | None = None,
) -> list[RemediationEvidenceRecord]:
    """Retrieve all evidence records submitted for or explicitly linked to an action."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT re.*
            FROM remediation_evidence AS re
            LEFT JOIN evidence_action_links AS eal ON re.id = eal.evidence_id
            WHERE re.action_id = ? OR eal.action_id = ?
            ORDER BY re.submitted_at DESC;
            """,
            (action_id, action_id),
        ).fetchall()
    return [RemediationEvidenceRecord.model_validate(dict(row)) for row in rows]


def get_all_evidence(db_path: Path | None = None) -> list[RemediationEvidenceRecord]:
    """Retrieve all remediation evidence records ordered by submission time descending."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM remediation_evidence ORDER BY submitted_at DESC;"
        ).fetchall()
    return [RemediationEvidenceRecord.model_validate(dict(row)) for row in rows]


def get_links_for_evidence(
    evidence_id: str,
    db_path: Path | None = None,
) -> list[EvidenceActionLinkRecord]:
    """Return all explicit action links associated with a given evidence item."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM evidence_action_links
            WHERE evidence_id = ?
            ORDER BY created_at ASC;
            """,
            (evidence_id,),
        ).fetchall()
    return [EvidenceActionLinkRecord.model_validate(dict(row)) for row in rows]


def link_evidence_to_action_with_event(
    *,
    evidence_id: str,
    action_id: str,
    relationship_description: str | None,
    actor_id: str,
    actor_display_name: str | None,
    is_demo_identity: bool,
    finding_id: str | None,
    db_path: Path | None = None,
) -> tuple[EvidenceActionLinkRecord, RemediationEventRecord]:
    """Atomically link an existing evidence file to another approved action and log event."""
    now = utc_now_iso()
    link_id = generate_uuid()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO evidence_action_links (
                id, evidence_id, action_id, relationship_description, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?);
            """,
            (link_id, evidence_id, action_id, relationship_description, actor_id, now),
        )
        event = RemediationEventCreate(
            entity_type=RemediationEntityType.EVIDENCE,
            entity_id=evidence_id,
            action_id=action_id,
            finding_id=finding_id,
            event_type="EVIDENCE_LINKED",
            new_value=relationship_description or f"Linked evidence {evidence_id} to action {action_id}",
            actor_id=actor_id,
            actor_display_name=actor_display_name,
            is_demo_identity=is_demo_identity,
            comment=relationship_description,
            created_at=now,
        )
        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute(
            "SELECT * FROM evidence_action_links WHERE id = ?;",
            (link_id,),
        ).fetchone()
        assert row is not None
        return EvidenceActionLinkRecord.model_validate(dict(row)), ev_record


def update_evidence_verification_atomic(
    *,
    evidence_id: str,
    expected_status: RemediationEvidenceStatus,
    expected_version: int,
    new_status: RemediationEvidenceStatus,
    verification_notes: str | None,
    verified_by: str,
    event: RemediationEventCreate,
    verified_at: str | None = None,
    db_path: Path | None = None,
) -> tuple[RemediationEvidenceRecord, RemediationEventRecord]:
    """Atomically update evidence verification status with optimistic concurrency check."""
    now = verified_at or utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE remediation_evidence
            SET evidence_status = ?,
                evidence_version = evidence_version + 1,
                verification_notes = ?,
                verified_by = ?,
                verified_at = ?,
                updated_at = ?
            WHERE id = ?
              AND evidence_status = ?
              AND evidence_version = ?;
            """,
            (
                new_status.value,
                verification_notes,
                verified_by,
                now,
                now,
                evidence_id,
                expected_status.value,
                expected_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT evidence_status, evidence_version FROM remediation_evidence WHERE id = ?;",
                (evidence_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Remediation evidence '{evidence_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent verification conflict on evidence '{evidence_id}': "
                f"expected status='{expected_status.value}' v{expected_version}, "
                f"found status='{existing['evidence_status']}' v{existing['evidence_version']}."
            )

        ev_record = rem_event_repo.record_remediation_event_in_conn(conn, event)
        row = conn.execute(
            "SELECT * FROM remediation_evidence WHERE id = ?;",
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise DatabaseError(f"Updated evidence '{evidence_id}' could not be reloaded.")
        return RemediationEvidenceRecord.model_validate(dict(row)), ev_record
