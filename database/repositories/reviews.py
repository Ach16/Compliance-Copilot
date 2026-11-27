"""Repository for append-only compliance officer review audit events."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import NoReturn

from database.db import database_connection, transaction
from database.schemas import ReviewEntityType, ReviewEventCreate, ReviewEventRecord
from utils.exceptions import DatabaseError

_INSERT_REVIEW_EVENT_SQL = """
INSERT INTO review_events (
    id, entity_type, entity_id, finding_id, event_type,
    reviewer_id, reviewer_display_name, is_demo_identity,
    decision, previous_state, new_state, old_value, new_value,
    comment, generation_version, timestamp
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
"""


def record_review_event_in_conn(
    conn: sqlite3.Connection,
    data: ReviewEventCreate,
) -> ReviewEventRecord:
    """Append an immutable review audit event inside an existing SQLite transaction."""
    try:
        conn.execute(
            _INSERT_REVIEW_EVENT_SQL,
            (
                data.id,
                data.entity_type.value,
                data.entity_id,
                data.finding_id,
                data.event_type,
                data.reviewer_id,
                data.reviewer_display_name,
                int(data.is_demo_identity),
                data.decision.value,
                data.previous_state,
                data.new_state,
                data.old_value,
                data.new_value,
                data.comment,
                data.generation_version,
                data.timestamp,
            ),
        )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to append review audit event: {exc}") from exc

    row = conn.execute(
        "SELECT * FROM review_events WHERE id = ?;",
        (data.id,),
    ).fetchone()
    if row is None:
        raise DatabaseError(f"Inserted review audit event {data.id} could not be loaded.")
    return ReviewEventRecord.model_validate(dict(row))


def record_review_event(
    data: ReviewEventCreate, db_path: Path | None = None
) -> ReviewEventRecord:
    """Append a new immutable review audit event in its own transaction."""
    with transaction(db_path) as conn:
        return record_review_event_in_conn(conn, data)


def get_review_history_for_finding(
    finding_id: str, db_path: Path | None = None
) -> list[ReviewEventRecord]:
    """Retrieve chronological audit history for a specific finding and linked entities."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM review_events
            WHERE finding_id = ?
               OR (entity_type = 'FINDING' AND entity_id = ?)
            ORDER BY timestamp ASC, rowid ASC;
            """,
            (finding_id, finding_id),
        ).fetchall()
    return [ReviewEventRecord.model_validate(dict(row)) for row in rows]


def get_review_history_for_entity(
    entity_type: ReviewEntityType | str,
    entity_id: str,
    db_path: Path | None = None,
) -> list[ReviewEventRecord]:
    """Retrieve chronological audit history for a specific reviewed entity."""
    validated_type = ReviewEntityType(entity_type)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM review_events
            WHERE entity_type = ? AND entity_id = ?
            ORDER BY timestamp ASC, rowid ASC;
            """,
            (validated_type.value, entity_id),
        ).fetchall()
    return [ReviewEventRecord.model_validate(dict(row)) for row in rows]


def get_review_events_filtered(
    *,
    entity_type: ReviewEntityType | str | None = None,
    entity_id: str | None = None,
    finding_id: str | None = None,
    reviewer_id: str | None = None,
    decision: str | None = None,
    db_path: Path | None = None,
) -> list[ReviewEventRecord]:
    """Retrieve chronological audit events filtered by optional entity/reviewer attributes."""
    clauses: list[str] = []
    params: list[object] = []

    if entity_type is not None:
        clauses.append("entity_type = ?")
        params.append(ReviewEntityType(entity_type).value)
    if entity_id is not None:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if finding_id is not None:
        clauses.append("finding_id = ?")
        params.append(finding_id)
    if reviewer_id is not None:
        clauses.append("reviewer_id = ?")
        params.append(reviewer_id)
    if decision is not None:
        clauses.append("decision = ?")
        params.append(decision)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM review_events {where_sql} ORDER BY timestamp ASC, rowid ASC;",
            tuple(params),
        ).fetchall()
    return [ReviewEventRecord.model_validate(dict(row)) for row in rows]


def get_review_events_by_document(
    document_id: str, db_path: Path | None = None
) -> list[ReviewEventRecord]:
    """Retrieve chronological audit events associated with any finding for a regulatory document."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT re.*
            FROM review_events AS re
            INNER JOIN findings AS f ON re.finding_id = f.id
            INNER JOIN obligations AS o ON f.obligation_id = o.id
            INNER JOIN clauses AS c ON o.clause_id = c.id
            WHERE c.document_id = ?
            ORDER BY re.timestamp ASC, re.rowid ASC;
            """,
            (document_id,),
        ).fetchall()
    return [ReviewEventRecord.model_validate(dict(row)) for row in rows]


def get_all_review_events(db_path: Path | None = None) -> list[ReviewEventRecord]:
    """Retrieve all review audit events ordered chronologically."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM review_events ORDER BY timestamp ASC, rowid ASC;"
        ).fetchall()
    return [ReviewEventRecord.model_validate(dict(row)) for row in rows]


def update_review_event(*args: object, **kwargs: object) -> NoReturn:
    """Explicitly prohibit updating review events (append-only audit log)."""
    raise DatabaseError("review_events is append-only: UPDATE operations are prohibited.")


def delete_review_event(*args: object, **kwargs: object) -> NoReturn:
    """Explicitly prohibit deleting review events (append-only audit log)."""
    raise DatabaseError("review_events is append-only: DELETE operations are prohibited.")
