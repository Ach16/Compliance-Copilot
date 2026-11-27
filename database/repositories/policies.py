"""Repository for internal policies, control register entries, chunks, and mappings."""

from __future__ import annotations

import json
from pathlib import Path

from database.db import database_connection, transaction
from database.schemas import (
    ObligationPolicyMappingCreate,
    ObligationPolicyMappingRecord,
    PolicyChunkCreate,
    PolicyChunkRecord,
    PolicyCreate,
    PolicyRecord,
    PolicySourceType,
    PolicyStatus,
)
from utils.date_utils import utc_now_iso


def insert_policy(data: PolicyCreate, db_path: Path | None = None) -> PolicyRecord:
    """Insert an internal policy or control record into the unified policies table."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO policies (
                id, source, source_type, section, control_id, title,
                text, department, owner_role, status, policy_category,
                version_number, is_active_version, effective_date,
                last_reviewed_date, file_name, file_path, file_hash,
                control_objective, control_frequency, evidence_requirements,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.source,
                data.source_type.value,
                data.section,
                data.control_id,
                data.title,
                data.text,
                data.department,
                data.owner_role,
                data.status.value,
                data.policy_category,
                data.version_number,
                int(data.is_active_version),
                data.effective_date,
                data.last_reviewed_date,
                data.file_name,
                data.file_path,
                data.file_hash,
                data.control_objective,
                data.control_frequency,
                data.evidence_requirements,
                now,
                now,
            ),
        )
    record = get_policy_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def insert_control(data: PolicyCreate, db_path: Path | None = None) -> PolicyRecord:
    """Insert a control register entry, ensuring source_type='Control'."""
    if data.source_type not in {PolicySourceType.CONTROL, PolicySourceType.CONTROL_UPPER}:
        data = data.model_copy(update={"source_type": PolicySourceType.CONTROL})
    return insert_policy(data, db_path=db_path)


def get_policy_by_id(policy_id: str, db_path: Path | None = None) -> PolicyRecord | None:
    """Retrieve a policy or control record by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM policies WHERE id = ?;",
            (policy_id,),
        ).fetchone()
    return PolicyRecord.model_validate(dict(row)) if row else None


def find_policy_by_hash(file_hash: str, db_path: Path | None = None) -> PolicyRecord | None:
    """Find a policy document by its SHA-256 file hash."""
    cleaned = file_hash.strip()
    if not cleaned:
        return None
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM policies WHERE file_hash = ? ORDER BY version_number DESC LIMIT 1;",
            (cleaned,),
        ).fetchone()
    return PolicyRecord.model_validate(dict(row)) if row else None


def get_latest_policy_version(source: str, db_path: Path | None = None) -> int:
    """Return the highest existing version_number for a policy source name, or 0 if none."""
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(version_number), 0) AS max_ver FROM policies WHERE source = ?;",
            (source.strip(),),
        ).fetchone()
    return int(row["max_ver"]) if row else 0


def deactivate_policy_versions(
    source: str,
    *,
    except_policy_id: str | None = None,
    db_path: Path | None = None,
) -> list[str]:
    """Mark prior policy versions for `source` as inactive while preserving historical records."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        if except_policy_id:
            rows = conn.execute(
                "SELECT id FROM policies WHERE source = ? AND is_active_version = 1 AND id != ?;",
                (source.strip(), except_policy_id),
            ).fetchall()
            conn.execute(
                """
                UPDATE policies
                SET is_active_version = 0, updated_at = ?
                WHERE source = ? AND id != ?;
                """,
                (now, source.strip(), except_policy_id),
            )
        else:
            rows = conn.execute(
                "SELECT id FROM policies WHERE source = ? AND is_active_version = 1;",
                (source.strip(),),
            ).fetchall()
            conn.execute(
                "UPDATE policies SET is_active_version = 0, updated_at = ? WHERE source = ?;",
                (now, source.strip()),
            )
    return [str(r["id"]) for r in rows]


def get_all_policies(
    *, active_only: bool = False, db_path: Path | None = None
) -> list[PolicyRecord]:
    """Retrieve all policy and control records ordered by creation date descending."""
    where_sql = "WHERE is_active_version = 1" if active_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM policies {where_sql} ORDER BY created_at DESC, version_number DESC;"
        ).fetchall()
    return [PolicyRecord.model_validate(dict(row)) for row in rows]


def get_policies(db_path: Path | None = None) -> list[PolicyRecord]:
    """Retrieve all policy handbook entries (source_type='Policy')."""
    return search_policies_by_source_type(PolicySourceType.POLICY, db_path=db_path)


def get_controls(db_path: Path | None = None) -> list[PolicyRecord]:
    """Retrieve all control register entries (source_type='Control')."""
    return search_policies_by_source_type(PolicySourceType.CONTROL, db_path=db_path)


def search_policies_by_source_type(
    source_type: PolicySourceType | str,
    status: PolicyStatus | str | None = None,
    db_path: Path | None = None,
) -> list[PolicyRecord]:
    """Search policies or controls filtered by source_type and optional status."""
    validated_type = PolicySourceType(source_type)
    if status is not None:
        validated_status = PolicyStatus(status)
        query = (
            "SELECT * FROM policies WHERE lower(source_type) = lower(?) AND status = ? "
            "ORDER BY created_at DESC;"
        )
        params: tuple[str, ...] = (validated_type.value, validated_status.value)
    else:
        query = "SELECT * FROM policies WHERE lower(source_type) = lower(?) ORDER BY created_at DESC;"
        params = (validated_type.value,)

    with database_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [PolicyRecord.model_validate(dict(row)) for row in rows]


def insert_policy_chunks_bulk(
    chunks: list[PolicyChunkCreate],
    db_path: Path | None = None,
) -> list[PolicyChunkRecord]:
    """Atomically insert policy chunks for a policy record."""
    if not chunks:
        return []
    now = utc_now_iso()
    rows = [
        (
            c.id,
            c.policy_id,
            c.chunk_index,
            c.section_number,
            c.section_title,
            c.page_number,
            c.chunk_text,
            c.chunk_hash,
            now,
        )
        for c in chunks
    ]
    with transaction(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO policy_chunks (
                id, policy_id, chunk_index, section_number, section_title,
                page_number, chunk_text, chunk_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            rows,
        )
    return get_policy_chunks_by_policy(chunks[0].policy_id, db_path=db_path)


def get_policy_chunks_by_policy(
    policy_id: str, db_path: Path | None = None
) -> list[PolicyChunkRecord]:
    """Retrieve all chunks for a given policy ordered by chunk_index."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM policy_chunks WHERE policy_id = ? ORDER BY chunk_index ASC;",
            (policy_id,),
        ).fetchall()
    return [PolicyChunkRecord.model_validate(dict(row)) for row in rows]


def get_all_active_policy_chunks(
    db_path: Path | None = None,
) -> list[tuple[PolicyChunkRecord, PolicyRecord]]:
    """Return `(chunk, parent_policy)` pairs for all active policy versions."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                pc.id AS c_id, pc.policy_id AS c_policy_id, pc.chunk_index AS c_chunk_index,
                pc.section_number AS c_section_number, pc.section_title AS c_section_title,
                pc.page_number AS c_page_number, pc.chunk_text AS c_chunk_text,
                pc.chunk_hash AS c_chunk_hash, pc.created_at AS c_created_at,
                p.*
            FROM policy_chunks AS pc
            INNER JOIN policies AS p ON pc.policy_id = p.id
            WHERE p.is_active_version = 1 AND p.status = 'Active'
            ORDER BY p.created_at ASC, pc.chunk_index ASC;
            """
        ).fetchall()

    results: list[tuple[PolicyChunkRecord, PolicyRecord]] = []
    for row in rows:
        d = dict(row)
        chunk = PolicyChunkRecord(
            id=d["c_id"],
            policy_id=d["c_policy_id"],
            chunk_index=d["c_chunk_index"],
            section_number=d["c_section_number"],
            section_title=d["c_section_title"],
            page_number=d["c_page_number"],
            chunk_text=d["c_chunk_text"],
            chunk_hash=d["c_chunk_hash"],
            created_at=d["c_created_at"],
        )
        policy = PolicyRecord.model_validate(d)
        results.append((chunk, policy))
    return results


def get_policy_chunk_by_id(
    chunk_id: str, db_path: Path | None = None
) -> PolicyChunkRecord | None:
    """Retrieve a single policy chunk by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM policy_chunks WHERE id = ?;", (chunk_id,)).fetchone()
    return PolicyChunkRecord.model_validate(dict(row)) if row else None


def insert_obligation_policy_mapping(
    data: ObligationPolicyMappingCreate,
    db_path: Path | None = None,
) -> ObligationPolicyMappingRecord:
    """Insert a versioned obligation-to-policy mapping record."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO obligation_policy_mapping (
                id, obligation_id, policy_id, chunk_id, policy_version,
                section_reference, source_page_number, similarity_score,
                coverage_status, evidence_quote, evidence_verification_status,
                evidence_similarity_score, mapping_reason, covered_components,
                uncovered_components, uncertainties, conflicting_evidence,
                requires_review, mapping_version, is_current, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.obligation_id,
                data.policy_id,
                data.chunk_id,
                data.policy_version,
                data.section_reference,
                data.source_page_number,
                data.similarity_score,
                data.coverage_status.value if data.coverage_status else None,
                data.evidence_quote,
                data.evidence_verification_status.value,
                data.evidence_similarity_score,
                data.mapping_reason,
                json.dumps(data.covered_components),
                json.dumps(data.uncovered_components),
                json.dumps(data.uncertainties),
                json.dumps(data.conflicting_evidence),
                int(data.requires_review),
                data.mapping_version,
                int(data.is_current),
                now,
                now,
            ),
        )
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM obligation_policy_mapping WHERE id = ?;",
            (data.id,),
        ).fetchone()
    assert row is not None
    return ObligationPolicyMappingRecord.model_validate(dict(row))


def get_mappings_by_obligation(
    obligation_id: str,
    *,
    current_only: bool = False,
    db_path: Path | None = None,
) -> list[ObligationPolicyMappingRecord]:
    """Retrieve all policy/control mappings associated with an obligation."""
    extra_filter = "AND is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM obligation_policy_mapping
            WHERE obligation_id = ? {extra_filter}
            ORDER BY similarity_score DESC, created_at ASC;
            """,
            (obligation_id,),
        ).fetchall()
    return [ObligationPolicyMappingRecord.model_validate(dict(row)) for row in rows]


def get_mappings_by_document(
    document_id: str,
    *,
    current_only: bool = True,
    db_path: Path | None = None,
) -> list[ObligationPolicyMappingRecord]:
    """Retrieve all obligation-to-policy mappings for a regulatory document."""
    extra_filter = "AND m.is_current = 1" if current_only else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT m.*
            FROM obligation_policy_mapping AS m
            INNER JOIN obligations AS o ON m.obligation_id = o.id
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE c.document_id = ? {extra_filter}
            ORDER BY c.sequence_order ASC, m.similarity_score DESC, m.created_at ASC;
            """,
            (document_id,),
        ).fetchall()
    return [ObligationPolicyMappingRecord.model_validate(dict(row)) for row in rows]


def mark_mappings_historical(
    obligation_id: str, db_path: Path | None = None
) -> int:
    """Mark prior mappings for an obligation as non-current without deleting mapping history."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE obligation_policy_mapping
            SET is_current = 0, updated_at = ?
            WHERE obligation_id = ? AND is_current = 1;
            """,
            (now, obligation_id),
        )
        return cursor.rowcount


def delete_mappings_for_obligation_version(
    obligation_id: str,
    mapping_version: str,
    db_path: Path | None = None,
) -> int:
    """Delete mappings for a specific `(obligation_id, mapping_version)` during explicit reprocess."""
    with transaction(db_path) as conn:
        cursor = conn.execute(
            """
            DELETE FROM obligation_policy_mapping
            WHERE obligation_id = ? AND mapping_version = ?;
            """,
            (obligation_id, mapping_version),
        )
        return cursor.rowcount
