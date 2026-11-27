"""Repository for extracted regulatory obligations, citation verification, and deduplication."""

from __future__ import annotations

from pathlib import Path

from database.db import database_connection, transaction
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    DeadlineType,
    ObligationCreate,
    ObligationRecord,
    ObligationType,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError


def insert_obligation(
    data: ObligationCreate, db_path: Path | None = None
) -> ObligationRecord:
    """Insert an extracted compliance obligation linked to a regulatory clause."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO obligations (
                id, clause_id, requirement, obligation_type, regulatory_action,
                applicable_entity, applicability_conditions, applicability_status,
                deadline_text, deadline_date, deadline_type, responsible_function,
                source_quote, citation_status, citation_match_score, source_page_number,
                ambiguity_flag, ambiguity_reason, duplicate_flag, duplicate_of,
                idempotency_key, extraction_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.clause_id,
                data.requirement,
                data.obligation_type.value,
                data.regulatory_action,
                data.applicable_entity,
                data.applicability_conditions,
                data.applicability_status.value,
                data.deadline_text,
                data.deadline_date,
                data.deadline_type.value,
                data.responsible_function,
                data.source_quote,
                data.citation_status.value,
                data.citation_match_score,
                data.source_page_number,
                int(data.ambiguity_flag),
                data.ambiguity_reason,
                int(data.duplicate_flag),
                data.duplicate_of,
                data.idempotency_key,
                data.extraction_version,
                now,
                now,
            ),
        )
    record = get_obligation_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def insert_obligations_with_verification(
    items: list[tuple[ObligationCreate, CitationStatus, float | None, int | None]],
    db_path: Path | None = None,
) -> list[ObligationRecord]:
    """Atomically insert validated obligations and apply independent verification statuses."""
    if not items:
        return []

    now = utc_now_iso()
    inserted_ids: list[str] = []
    with transaction(db_path) as conn:
        for data, ver_status, match_score, source_page in items:
            if match_score is not None and not (0.0 <= match_score <= 1.0):
                raise ValueError("citation_match_score must be between 0.0 and 1.0.")
            conn.execute(
                """
                INSERT INTO obligations (
                    id, clause_id, requirement, obligation_type, regulatory_action,
                    applicable_entity, applicability_conditions, applicability_status,
                    deadline_text, deadline_date, deadline_type, responsible_function,
                    source_quote, citation_status, citation_match_score, source_page_number,
                    ambiguity_flag, ambiguity_reason, duplicate_flag, duplicate_of,
                    idempotency_key, extraction_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    data.id,
                    data.clause_id,
                    data.requirement,
                    data.obligation_type.value,
                    data.regulatory_action,
                    data.applicable_entity,
                    data.applicability_conditions,
                    data.applicability_status.value,
                    data.deadline_text,
                    data.deadline_date,
                    data.deadline_type.value,
                    data.responsible_function,
                    data.source_quote,
                    ver_status.value,
                    match_score,
                    source_page if source_page is not None else data.source_page_number,
                    int(data.ambiguity_flag),
                    data.ambiguity_reason,
                    int(data.duplicate_flag),
                    data.duplicate_of,
                    data.idempotency_key,
                    data.extraction_version,
                    now,
                    now,
                ),
            )
            inserted_ids.append(data.id)

    placeholders = ", ".join("?" for _ in inserted_ids)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM obligations WHERE id IN ({placeholders}) ORDER BY created_at ASC;",
            tuple(inserted_ids),
        ).fetchall()
    by_id = {row["id"]: ObligationRecord.model_validate(dict(row)) for row in rows}
    return [by_id[oid] for oid in inserted_ids if oid in by_id]


def get_obligation_by_id(
    obligation_id: str, db_path: Path | None = None
) -> ObligationRecord | None:
    """Retrieve an obligation record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM obligations WHERE id = ?;",
            (obligation_id,),
        ).fetchone()
    return ObligationRecord.model_validate(dict(row)) if row else None


def find_obligation_by_idempotency_key(
    idempotency_key: str, db_path: Path | None = None
) -> ObligationRecord | None:
    """Look up an existing obligation by its deterministic idempotency key."""
    cleaned = idempotency_key.strip()
    if not cleaned:
        return None
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM obligations WHERE idempotency_key = ?;",
            (cleaned,),
        ).fetchone()
    return ObligationRecord.model_validate(dict(row)) if row else None


def get_obligations_by_document(
    document_id: str,
    *,
    citation_status: CitationStatus | str | None = None,
    obligation_type: ObligationType | str | None = None,
    ambiguity_only: bool = False,
    deadline_type: DeadlineType | str | None = None,
    limit: int | None = None,
    offset: int = 0,
    db_path: Path | None = None,
) -> list[ObligationRecord]:
    """Retrieve obligations for a document with optional filtering and pagination."""
    clauses_where = ["c.document_id = ?"]
    params: list[object] = [document_id]

    if citation_status is not None:
        clauses_where.append("o.citation_status = ?")
        params.append(CitationStatus(citation_status).value)
    if obligation_type is not None:
        clauses_where.append("o.obligation_type = ?")
        params.append(ObligationType(obligation_type).value)
    if ambiguity_only:
        clauses_where.append("o.ambiguity_flag = 1")
    if deadline_type is not None:
        clauses_where.append("o.deadline_type = ?")
        params.append(DeadlineType(deadline_type).value)

    where_sql = " AND ".join(clauses_where)
    limit_sql = ""
    if limit is not None:
        limit_sql = " LIMIT ? OFFSET ?"
        params.extend([limit, max(0, offset)])

    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT o.*
            FROM obligations AS o
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE {where_sql}
            ORDER BY c.sequence_order ASC, c.page_number ASC, o.created_at ASC
            {limit_sql};
            """,
            tuple(params),
        ).fetchall()
    return [ObligationRecord.model_validate(dict(row)) for row in rows]


def get_obligations_by_clause(
    clause_id: str, db_path: Path | None = None
) -> list[ObligationRecord]:
    """Retrieve all obligations linked to a specific clause."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM obligations
            WHERE clause_id = ?
            ORDER BY created_at ASC;
            """,
            (clause_id,),
        ).fetchall()
    return [ObligationRecord.model_validate(dict(row)) for row in rows]


def get_obligations_by_citation_status(
    citation_status: CitationStatus | str, db_path: Path | None = None
) -> list[ObligationRecord]:
    """Retrieve all obligations matching a given citation verification status."""
    validated = CitationStatus(citation_status)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM obligations WHERE citation_status = ? ORDER BY created_at ASC;",
            (validated.value,),
        ).fetchall()
    return [ObligationRecord.model_validate(dict(row)) for row in rows]


def get_obligations_by_type(
    obligation_type: ObligationType | str, db_path: Path | None = None
) -> list[ObligationRecord]:
    """Retrieve all obligations matching a given obligation classification."""
    validated = ObligationType(obligation_type)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM obligations WHERE obligation_type = ? ORDER BY created_at ASC;",
            (validated.value,),
        ).fetchall()
    return [ObligationRecord.model_validate(dict(row)) for row in rows]


def update_citation_verification(
    obligation_id: str,
    citation_status: CitationStatus | str,
    citation_match_score: float | None = None,
    source_page_number: int | None = None,
    db_path: Path | None = None,
) -> ObligationRecord:
    """Update citation verification status, match score, and resolved source page."""
    validated_status = CitationStatus(citation_status)
    if citation_match_score is not None and not (0.0 <= citation_match_score <= 1.0):
        raise ValueError("citation_match_score must be between 0.0 and 1.0.")
    if source_page_number is not None and source_page_number < 1:
        raise ValueError("source_page_number must be positive.")

    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE obligations
            SET citation_status = ?,
                citation_match_score = ?,
                source_page_number = COALESCE(?, source_page_number),
                updated_at = ?
            WHERE id = ?;
            """,
            (
                validated_status.value,
                citation_match_score,
                source_page_number,
                now,
                obligation_id,
            ),
        )
        if cursor.rowcount == 0:
            raise DatabaseError(f"Obligation not found: {obligation_id}")
    record = get_obligation_by_id(obligation_id, db_path=db_path)
    assert record is not None
    return record


def update_applicability(
    obligation_id: str,
    applicability_status: ApplicabilityStatus | str,
    applicable_entity: str | None = None,
    applicability_conditions: str | None = None,
    db_path: Path | None = None,
) -> ObligationRecord:
    """Update applicability status and optional entity/conditions metadata."""
    validated_status = ApplicabilityStatus(applicability_status)
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE obligations
            SET applicability_status = ?,
                applicable_entity = COALESCE(?, applicable_entity),
                applicability_conditions = COALESCE(?, applicability_conditions),
                updated_at = ?
            WHERE id = ?;
            """,
            (
                validated_status.value,
                applicable_entity,
                applicability_conditions,
                now,
                obligation_id,
            ),
        )
        if cursor.rowcount == 0:
            raise DatabaseError(f"Obligation not found: {obligation_id}")
    record = get_obligation_by_id(obligation_id, db_path=db_path)
    assert record is not None
    return record


def update_extraction_metadata(
    obligation_id: str,
    *,
    duplicate_flag: bool | None = None,
    duplicate_of: str | None = None,
    ambiguity_flag: bool | None = None,
    ambiguity_reason: str | None = None,
    db_path: Path | None = None,
) -> ObligationRecord:
    """Update deduplication or ambiguity metadata without altering source quotes."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE obligations
            SET duplicate_flag = COALESCE(?, duplicate_flag),
                duplicate_of = COALESCE(?, duplicate_of),
                ambiguity_flag = COALESCE(?, ambiguity_flag),
                ambiguity_reason = COALESCE(?, ambiguity_reason),
                updated_at = ?
            WHERE id = ?;
            """,
            (
                int(duplicate_flag) if duplicate_flag is not None else None,
                duplicate_of,
                int(ambiguity_flag) if ambiguity_flag is not None else None,
                ambiguity_reason,
                now,
                obligation_id,
            ),
        )
        if cursor.rowcount == 0:
            raise DatabaseError(f"Obligation not found: {obligation_id}")
    record = get_obligation_by_id(obligation_id, db_path=db_path)
    assert record is not None
    return record


def delete_obligations_by_document(document_id: str, db_path: Path | None = None) -> int:
    """Delete all obligations belonging to clauses of a document (for explicit force reprocess)."""
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            DELETE FROM obligations
            WHERE clause_id IN (SELECT id FROM clauses WHERE document_id = ?);
            """,
            (document_id,),
        )
        return cursor.rowcount
