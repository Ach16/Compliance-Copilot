"""Repository for organizations, documents, versions, clauses, and pipeline runs."""

from __future__ import annotations

import json
from pathlib import Path

from database.db import database_connection, transaction
from database.repositories.clauses import (
    get_child_clauses,
    get_clause_by_id,
    get_clauses_by_document,
    insert_clause,
)
from database.schemas import (
    ClauseCreate,
    ClauseRecord,
    DocumentCreate,
    DocumentRecord,
    DocumentStatus,
    DocumentVersionCreate,
    DocumentVersionRecord,
    OrganizationCreate,
    OrganizationRecord,
    PipelineRunCreate,
    PipelineRunRecord,
    PipelineRunStatus,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError


def insert_organization(data: OrganizationCreate, db_path: Path | None = None) -> OrganizationRecord:
    """Insert a new organization profile record."""
    now = utc_now_iso()
    jurisdictions_json = json.dumps(data.regulatory_jurisdictions)
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO organizations (
                id, name, entity_type, industry, regulatory_jurisdictions,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.name,
                data.entity_type.value,
                data.industry,
                jurisdictions_json,
                now,
                now,
            ),
        )
    record = get_organization_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def get_organization_by_id(
    organization_id: str, db_path: Path | None = None
) -> OrganizationRecord | None:
    """Retrieve an organization profile by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM organizations WHERE id = ?;",
            (organization_id,),
        ).fetchone()
    return OrganizationRecord.model_validate(dict(row)) if row else None


def insert_document(data: DocumentCreate, db_path: Path | None = None) -> DocumentRecord:
    """Insert regulatory document metadata."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, title, authority, document_type, reference_number,
                publication_date, effective_date, source_url, file_name,
                file_path, file_hash, version_number, status, uploaded_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.title,
                data.authority.value,
                data.document_type,
                data.reference_number,
                data.publication_date,
                data.effective_date,
                data.source_url,
                data.file_name,
                data.file_path,
                data.file_hash,
                data.version_number,
                data.status.value,
                now,
                now,
            ),
        )
    record = get_document_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def get_document_by_id(document_id: str, db_path: Path | None = None) -> DocumentRecord | None:
    """Retrieve a regulatory document record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?;",
            (document_id,),
        ).fetchone()
    return DocumentRecord.model_validate(dict(row)) if row else None


def get_all_documents(db_path: Path | None = None) -> list[DocumentRecord]:
    """Retrieve all regulatory documents ordered by upload timestamp descending."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY uploaded_at DESC;"
        ).fetchall()
    return [DocumentRecord.model_validate(dict(row)) for row in rows]


def update_document_status(
    document_id: str,
    status: DocumentStatus | str,
    db_path: Path | None = None,
) -> DocumentRecord:
    """Update the processing status of a document."""
    validated_status = DocumentStatus(status)
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE documents
            SET status = ?, updated_at = ?
            WHERE id = ?;
            """,
            (validated_status.value, now, document_id),
        )
        if cursor.rowcount == 0:
            raise DatabaseError(f"Document not found: {document_id}")
    record = get_document_by_id(document_id, db_path=db_path)
    assert record is not None
    return record


def find_document_by_hash(file_hash: str, db_path: Path | None = None) -> DocumentRecord | None:
    """Find a regulatory document by its file hash."""
    cleaned_hash = file_hash.strip()
    if not cleaned_hash:
        return None
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE file_hash = ?;",
            (cleaned_hash,),
        ).fetchone()
    return DocumentRecord.model_validate(dict(row)) if row else None


def register_document_version(
    data: DocumentVersionCreate, db_path: Path | None = None
) -> DocumentVersionRecord:
    """Register a new revision record for an existing regulatory document."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO document_versions (
                id, document_id, version_number, file_path, file_hash,
                uploaded_at, change_description
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.document_id,
                data.version_number,
                data.file_path,
                data.file_hash,
                now,
                data.change_description,
            ),
        )
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM document_versions WHERE id = ?;",
            (data.id,),
        ).fetchone()
    assert row is not None
    return DocumentVersionRecord.model_validate(dict(row))


def get_document_versions(
    document_id: str, db_path: Path | None = None
) -> list[DocumentVersionRecord]:
    """Retrieve all revision history entries for a document ordered by version."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM document_versions
            WHERE document_id = ?
            ORDER BY version_number ASC;
            """,
            (document_id,),
        ).fetchall()
    return [DocumentVersionRecord.model_validate(dict(row)) for row in rows]


def insert_pipeline_run(
    data: PipelineRunCreate, db_path: Path | None = None
) -> PipelineRunRecord:
    """Insert a pipeline run execution record for a document."""
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO pipeline_runs (
                id, document_id, stage, status, started_at,
                completed_at, error_message, records_processed,
                clauses_processed, obligations_extracted, exact_citations,
                probable_citations, unverified_citations, ambiguous_obligations,
                details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.document_id,
                data.stage,
                data.status.value,
                data.started_at,
                data.completed_at,
                data.error_message,
                data.records_processed,
                data.clauses_processed,
                data.obligations_extracted,
                data.exact_citations,
                data.probable_citations,
                data.unverified_citations,
                data.ambiguous_obligations,
                data.details_json,
            ),
        )
    with database_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?;", (data.id,)).fetchone()
    assert row is not None
    return PipelineRunRecord.model_validate(dict(row))


def update_pipeline_run_status(
    run_id: str,
    status: PipelineRunStatus | str,
    *,
    records_processed: int | None = None,
    clauses_processed: int | None = None,
    obligations_extracted: int | None = None,
    exact_citations: int | None = None,
    probable_citations: int | None = None,
    unverified_citations: int | None = None,
    ambiguous_obligations: int | None = None,
    details_json: str | None = None,
    error_message: str | None = None,
    db_path: Path | None = None,
) -> PipelineRunRecord:
    """Update the status, completion metadata, and metrics of a pipeline run."""
    validated_status = PipelineRunStatus(status)
    completed_at = utc_now_iso() if validated_status != PipelineRunStatus.RUNNING else None
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE pipeline_runs
            SET status = ?,
                completed_at = COALESCE(?, completed_at),
                error_message = COALESCE(?, error_message),
                records_processed = COALESCE(?, records_processed),
                clauses_processed = COALESCE(?, clauses_processed),
                obligations_extracted = COALESCE(?, obligations_extracted),
                exact_citations = COALESCE(?, exact_citations),
                probable_citations = COALESCE(?, probable_citations),
                unverified_citations = COALESCE(?, unverified_citations),
                ambiguous_obligations = COALESCE(?, ambiguous_obligations),
                details_json = COALESCE(?, details_json)
            WHERE id = ?;
            """,
            (
                validated_status.value,
                completed_at,
                error_message,
                records_processed,
                clauses_processed,
                obligations_extracted,
                exact_citations,
                probable_citations,
                unverified_citations,
                ambiguous_obligations,
                details_json,
                run_id,
            ),
        )
        if cursor.rowcount == 0:
            raise DatabaseError(f"Pipeline run not found: {run_id}")
    with database_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?;", (run_id,)).fetchone()
    assert row is not None
    return PipelineRunRecord.model_validate(dict(row))


def get_latest_pipeline_run(
    document_id: str,
    stage: str,
    db_path: Path | None = None,
) -> PipelineRunRecord | None:
    """Retrieve the most recent pipeline run for a document and stage."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM pipeline_runs
            WHERE document_id = ? AND stage = ?
            ORDER BY started_at DESC
            LIMIT 1;
            """,
            (document_id, stage),
        ).fetchone()
    return PipelineRunRecord.model_validate(dict(row)) if row else None
