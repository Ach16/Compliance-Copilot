"""Repository for policy mappings, compliance findings, evidence, and corrective actions."""

from __future__ import annotations

import json
from pathlib import Path

from database.db import database_connection, transaction
from database.repositories import reviews as review_repo
from database.repositories.actions import get_actions_by_finding, insert_action
from database.repositories.policies import (
    get_mappings_by_obligation,
    insert_obligation_policy_mapping,
)
from database.schemas import (
    FindingCreate,
    FindingEvidenceCreate,
    FindingEvidenceRecord,
    FindingRecord,
    ReviewEventCreate,
    ReviewEventRecord,
    ReviewState,
    SeverityLevel,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, ReviewConflictError


def insert_finding(data: FindingCreate, db_path: Path | None = None) -> FindingRecord:
    """Insert a compliance gap analysis finding (always unapproved on creation)."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO findings (
                id, obligation_id, status, severity, severity_score,
                review_priority, review_priority_level, review_state,
                analysis_summary, gap_description, rationale,
                applicability_status, citation_status, evidence_status,
                covered_components, missing_requirements, partial_requirements,
                decomposed_components, contradictions, uncertainties,
                severity_rationale, priority_rationale, ambiguity_flag,
                analysis_version, is_current, idempotency_key,
                created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            );
            """,
            (
                data.id,
                data.obligation_id,
                data.status.value,
                data.severity.value,
                data.severity_score,
                data.review_priority,
                data.review_priority_level.value,
                data.review_state.value,
                data.analysis_summary,
                data.gap_description,
                data.rationale,
                data.applicability_status,
                data.citation_status,
                data.evidence_status,
                json.dumps(data.covered_components),
                json.dumps(data.missing_requirements),
                json.dumps(data.partial_requirements),
                json.dumps(data.decomposed_components),
                json.dumps(data.contradictions),
                json.dumps(data.uncertainties),
                data.severity_rationale,
                data.priority_rationale,
                int(data.ambiguity_flag),
                data.analysis_version,
                int(data.is_current),
                data.idempotency_key,
                now,
                now,
            ),
        )
    record = get_finding_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def get_finding_by_id(finding_id: str, db_path: Path | None = None) -> FindingRecord | None:
    """Retrieve a finding record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM findings WHERE id = ?;",
            (finding_id,),
        ).fetchone()
    return FindingRecord.model_validate(dict(row)) if row else None


def get_findings(
    *, current_only: bool = False, db_path: Path | None = None
) -> list[FindingRecord]:
    """Retrieve findings ordered by review priority descending."""
    where_sql = "WHERE is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM findings {where_sql} ORDER BY review_priority DESC, created_at DESC;"
        ).fetchall()
    return [FindingRecord.model_validate(dict(row)) for row in rows]


def get_findings_by_obligation(
    obligation_id: str,
    *,
    current_only: bool = False,
    db_path: Path | None = None,
) -> list[FindingRecord]:
    """Retrieve all findings (current or historical) associated with an obligation."""
    extra_filter = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM findings
            WHERE obligation_id = ? {extra_filter}
            ORDER BY is_current DESC, created_at DESC;
            """,
            (obligation_id,),
        ).fetchall()
    return [FindingRecord.model_validate(dict(row)) for row in rows]


def get_findings_by_document(
    document_id: str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[FindingRecord]:
    """Retrieve findings for all obligations belonging to a regulatory document."""
    extra_filter = "AND f.is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT f.*
            FROM findings AS f
            INNER JOIN obligations AS o ON f.obligation_id = o.id
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE c.document_id = ? {extra_filter}
            ORDER BY f.review_priority DESC, c.sequence_order ASC, f.created_at DESC;
            """,
            (document_id,),
        ).fetchall()
    return [FindingRecord.model_validate(dict(row)) for row in rows]


def mark_findings_historical(
    obligation_id: str,
    *,
    analysis_version: str | None = None,
    db_path: Path | None = None,
) -> int:
    """Mark prior findings for an obligation as historical without deleting audit/finding records."""
    now = utc_now_iso()
    params: list[object] = [now, obligation_id]
    version_sql = ""
    if analysis_version:
        version_sql = "AND analysis_version = ?"
        params.append(analysis_version)

    with transaction(db_path) as conn:
        cursor = conn.execute(
            f"""
            UPDATE findings
            SET is_current = 0, updated_at = ?
            WHERE obligation_id = ? AND is_current = 1 {version_sql};
            """,
            tuple(params),
        )
        return cursor.rowcount


def get_findings_by_review_state(
    review_state: ReviewState | str, db_path: Path | None = None
) -> list[FindingRecord]:
    """Retrieve findings filtered by officer review state."""
    validated_state = ReviewState(review_state)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM findings
            WHERE review_state = ?
            ORDER BY review_priority DESC, created_at DESC;
            """,
            (validated_state.value,),
        ).fetchall()
    return [FindingRecord.model_validate(dict(row)) for row in rows]


def get_findings_by_severity(
    severity: SeverityLevel | str, db_path: Path | None = None
) -> list[FindingRecord]:
    """Retrieve findings filtered by severity level."""
    validated_severity = SeverityLevel(severity)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM findings
            WHERE severity = ?
            ORDER BY review_priority DESC, created_at DESC;
            """,
            (validated_severity.value,),
        ).fetchall()
    return [FindingRecord.model_validate(dict(row)) for row in rows]


def insert_finding_evidence(
    data: FindingEvidenceCreate, db_path: Path | None = None
) -> FindingEvidenceRecord:
    """Insert supporting or contradictory evidence linked to a finding."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO finding_evidence (
                id, finding_id, mapping_id, evidence_type, source_id,
                source_reference, evidence_text, evidence_source,
                verification_status, page_number, relevance_score, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.finding_id,
                data.mapping_id,
                data.evidence_type.value,
                data.source_id,
                data.source_reference,
                data.evidence_text,
                data.evidence_source,
                data.verification_status,
                data.page_number,
                data.relevance_score,
                now,
            ),
        )
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM finding_evidence WHERE id = ?;",
            (data.id,),
        ).fetchone()
    assert row is not None
    return FindingEvidenceRecord.model_validate(dict(row))


def insert_finding_evidence_bulk(
    items: list[FindingEvidenceCreate], db_path: Path | None = None
) -> list[FindingEvidenceRecord]:
    """Atomically insert multiple traceable evidence items for one or more findings."""
    if not items:
        return []
    now = utc_now_iso()
    rows = [
        (
            item.id,
            item.finding_id,
            item.mapping_id,
            item.evidence_type.value,
            item.source_id,
            item.source_reference,
            item.evidence_text,
            item.evidence_source,
            item.verification_status,
            item.page_number,
            item.relevance_score,
            now,
        )
        for item in items
    ]
    with transaction(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO finding_evidence (
                id, finding_id, mapping_id, evidence_type, source_id,
                source_reference, evidence_text, evidence_source,
                verification_status, page_number, relevance_score, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            rows,
        )
    return get_evidence_by_finding(items[0].finding_id, db_path=db_path)


def get_evidence_by_finding(
    finding_id: str, db_path: Path | None = None
) -> list[FindingEvidenceRecord]:
    """Retrieve all evidence items associated with a finding."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM finding_evidence
            WHERE finding_id = ?
            ORDER BY relevance_score DESC, created_at ASC;
            """,
            (finding_id,),
        ).fetchall()
    return [FindingEvidenceRecord.model_validate(dict(row)) for row in rows]


def update_finding_review_atomic(
    *,
    finding_id: str,
    expected_review_state: ReviewState,
    expected_review_version: int,
    new_review_state: ReviewState,
    reviewed_by: str,
    review_comment: str | None,
    acknowledged_limitations: bool,
    audit_event: ReviewEventCreate,
    reviewed_at: str | None = None,
    db_path: Path | None = None,
) -> tuple[FindingRecord, ReviewEventRecord]:
    """Atomically update a finding's review state/metadata and append its audit event."""
    now = reviewed_at or utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE findings
            SET review_state = ?,
                review_version = review_version + 1,
                reviewed_by = ?,
                reviewed_at = ?,
                review_comment = ?,
                acknowledged_limitations = ?,
                updated_at = ?
            WHERE id = ?
              AND review_state = ?
              AND review_version = ?;
            """,
            (
                new_review_state.value,
                reviewed_by,
                now,
                review_comment,
                int(acknowledged_limitations),
                now,
                finding_id,
                expected_review_state.value,
                expected_review_version,
            ),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT review_state, review_version FROM findings WHERE id = ?;",
                (finding_id,),
            ).fetchone()
            if existing is None:
                raise DatabaseError(f"Finding '{finding_id}' was not found.")
            raise ReviewConflictError(
                f"Concurrent review conflict on finding '{finding_id}': "
                f"expected state='{expected_review_state.value}' v{expected_review_version}, "
                f"found state='{existing['review_state']}' v{existing['review_version']}."
            )

        event_record = review_repo.record_review_event_in_conn(conn, audit_event)
        updated_row = conn.execute(
            "SELECT * FROM findings WHERE id = ?;",
            (finding_id,),
        ).fetchone()
        if updated_row is None:
            raise DatabaseError(f"Updated finding '{finding_id}' could not be reloaded.")
        return FindingRecord.model_validate(dict(updated_row)), event_record
