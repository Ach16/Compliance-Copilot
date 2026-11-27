"""Repository for extracted regulatory clauses, clause pages, and hierarchical retrieval."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from database.db import database_connection, transaction
from database.schemas import ClauseCreate, ClausePageCreate, ClausePageRecord, ClauseRecord
from utils.date_utils import utc_now_iso


def insert_clause(data: ClauseCreate, db_path: Path | None = None) -> ClauseRecord:
    """Insert a single extracted regulatory clause."""
    now = utc_now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO clauses (
                id, document_id, parent_clause_id, clause_number, page_number,
                end_page, clause_text, normalized_text, clause_type,
                extraction_method, sequence_order, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                data.id,
                data.document_id,
                data.parent_clause_id,
                data.clause_number,
                data.page_number,
                data.end_page,
                data.clause_text,
                data.normalized_text,
                data.clause_type,
                data.extraction_method,
                data.sequence_order,
                now,
            ),
        )
    record = get_clause_by_id(data.id, db_path=db_path)
    assert record is not None
    return record


def insert_clauses_bulk(
    clauses: list[ClauseCreate],
    db_path: Path | None = None,
) -> list[ClauseRecord]:
    """Atomically insert an ordered list of clauses in a single SQLite transaction."""
    if not clauses:
        return []

    now = utc_now_iso()
    rows_to_insert = [
        (
            clause.id,
            clause.document_id,
            clause.parent_clause_id,
            clause.clause_number,
            clause.page_number,
            clause.end_page,
            clause.clause_text,
            clause.normalized_text,
            clause.clause_type,
            clause.extraction_method,
            clause.sequence_order,
            now,
        )
        for clause in clauses
    ]

    with transaction(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO clauses (
                id, document_id, parent_clause_id, clause_number, page_number,
                end_page, clause_text, normalized_text, clause_type,
                extraction_method, sequence_order, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            rows_to_insert,
        )

    return get_clauses_by_document(clauses[0].document_id, db_path=db_path)


def insert_clause_pages_bulk(
    clause_pages: list[ClausePageCreate],
    db_path: Path | None = None,
) -> list[ClausePageRecord]:
    """Insert per-page text records for extracted clauses."""
    if not clause_pages:
        return []

    now = utc_now_iso()
    rows = [
        (
            cp.id,
            cp.clause_id,
            cp.document_id,
            cp.page_number,
            cp.page_text,
            now,
        )
        for cp in clause_pages
    ]
    with transaction(db_path) as conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO clause_pages (
                id, clause_id, document_id, page_number, page_text, created_at
            ) VALUES (?, ?, ?, ?, ?, ?);
            """,
            rows,
        )
    return get_clause_pages_by_document(clause_pages[0].document_id, db_path=db_path)


def get_clause_pages_by_clause(
    clause_id: str, db_path: Path | None = None
) -> list[ClausePageRecord]:
    """Retrieve page-level text entries for a single clause ordered by page number."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM clause_pages
            WHERE clause_id = ?
            ORDER BY page_number ASC;
            """,
            (clause_id,),
        ).fetchall()
    return [ClausePageRecord.model_validate(dict(row)) for row in rows]


def get_clause_pages_by_document(
    document_id: str, db_path: Path | None = None
) -> list[ClausePageRecord]:
    """Retrieve all page-level clause text entries for a document."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM clause_pages
            WHERE document_id = ?
            ORDER BY page_number ASC, created_at ASC;
            """,
            (document_id,),
        ).fetchall()
    return [ClausePageRecord.model_validate(dict(row)) for row in rows]


def get_clause_by_id(clause_id: str, db_path: Path | None = None) -> ClauseRecord | None:
    """Retrieve a clause by ID."""
    with database_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM clauses WHERE id = ?;", (clause_id,)).fetchone()
    return ClauseRecord.model_validate(dict(row)) if row else None


def get_clauses_by_document(
    document_id: str, db_path: Path | None = None
) -> list[ClauseRecord]:
    """Retrieve all clauses belonging to a document in deterministic extraction order."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM clauses
            WHERE document_id = ?
            ORDER BY sequence_order ASC, page_number ASC, clause_number ASC, created_at ASC;
            """,
            (document_id,),
        ).fetchall()
    return [ClauseRecord.model_validate(dict(row)) for row in rows]


def get_child_clauses(
    parent_clause_id: str, db_path: Path | None = None
) -> list[ClauseRecord]:
    """Retrieve direct child clauses for a given parent clause ID."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM clauses
            WHERE parent_clause_id = ?
            ORDER BY sequence_order ASC, page_number ASC, clause_number ASC, created_at ASC;
            """,
            (parent_clause_id,),
        ).fetchall()
    return [ClauseRecord.model_validate(dict(row)) for row in rows]


def get_hierarchical_clauses(
    document_id: str, db_path: Path | None = None
) -> list[dict[str, Any]]:
    """Retrieve clauses for a document structured as a nested parent-child tree."""
    flat_clauses = get_clauses_by_document(document_id, db_path=db_path)
    nodes_by_id: dict[str, dict[str, Any]] = {
        clause.id: {"clause": clause, "children": []} for clause in flat_clauses
    }
    roots: list[dict[str, Any]] = []
    for clause in flat_clauses:
        node = nodes_by_id[clause.id]
        if clause.parent_clause_id and clause.parent_clause_id in nodes_by_id:
            nodes_by_id[clause.parent_clause_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def delete_clauses_by_document(document_id: str, db_path: Path | None = None) -> int:
    """Delete all clauses for a document (used only for controlled failed-run retries)."""
    with transaction(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM clauses WHERE document_id = ?;",
            (document_id,),
        )
        return cursor.rowcount
