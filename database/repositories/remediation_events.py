"""Repository for append-only Stage 10 remediation lifecycle & evidence audit events."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import NoReturn

from database.db import database_connection, transaction
from database.schemas import (
    RemediationEntityType,
    RemediationEventCreate,
    RemediationEventRecord,
)
from utils.exceptions import DatabaseError

_INSERT_REMEDIATION_EVENT_SQL = """
INSERT INTO remediation_events (
    id, entity_type, entity_id, action_id, finding_id, event_type,
    previous_status, new_status, old_value, new_value,
    actor_id, actor_display_name, is_demo_identity, comment, created_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
"""


def record_remediation_event_in_conn(
    conn: sqlite3.Connection,
    data: RemediationEventCreate,
) -> RemediationEventRecord:
    """Append an immutable remediation audit event inside an open SQLite transaction."""
    try:
        conn.execute(
            _INSERT_REMEDIATION_EVENT_SQL,
            (
                data.id,
                data.entity_type.value,
                data.entity_id,
                data.action_id,
                data.finding_id,
                data.event_type,
                data.previous_status,
                data.new_status,
                data.old_value,
                data.new_value,
                data.actor_id,
                data.actor_display_name,
                int(data.is_demo_identity),
                data.comment,
                data.created_at,
            ),
        )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to append remediation audit event: {exc}") from exc

    row = conn.execute(
        "SELECT * FROM remediation_events WHERE id = ?;",
        (data.id,),
    ).fetchone()
    if row is None:
        raise DatabaseError(f"Inserted remediation event '{data.id}' could not be reloaded.")
    return RemediationEventRecord.model_validate(dict(row))


def record_remediation_event(
    data: RemediationEventCreate,
    db_path: Path | None = None,
) -> RemediationEventRecord:
    """Append an immutable remediation audit event in its own transaction."""
    with transaction(db_path) as conn:
        return record_remediation_event_in_conn(conn, data)


def get_remediation_events_for_action(
    action_id: str,
    db_path: Path | None = None,
) -> list[RemediationEventRecord]:
    """Return chronological remediation history for a specific corrective action."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM remediation_events
            WHERE action_id = ?
               OR (entity_type = 'ACTION' AND entity_id = ?)
            ORDER BY created_at ASC, rowid ASC;
            """,
            (action_id, action_id),
        ).fetchall()
    return [RemediationEventRecord.model_validate(dict(row)) for row in rows]


def get_remediation_events_for_finding(
    finding_id: str,
    db_path: Path | None = None,
) -> list[RemediationEventRecord]:
    """Return chronological remediation history associated with a finding."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM remediation_events
            WHERE finding_id = ?
               OR (entity_type = 'FINDING' AND entity_id = ?)
            ORDER BY created_at ASC, rowid ASC;
            """,
            (finding_id, finding_id),
        ).fetchall()
    return [RemediationEventRecord.model_validate(dict(row)) for row in rows]


def get_remediation_events_for_entity(
    entity_type: RemediationEntityType | str,
    entity_id: str,
    db_path: Path | None = None,
) -> list[RemediationEventRecord]:
    """Return chronological remediation history for an entity."""
    validated = RemediationEntityType(entity_type)
    with database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM remediation_events
            WHERE entity_type = ? AND entity_id = ?
            ORDER BY created_at ASC, rowid ASC;
            """,
            (validated.value, entity_id),
        ).fetchall()
    return [RemediationEventRecord.model_validate(dict(row)) for row in rows]


def get_all_remediation_events(db_path: Path | None = None) -> list[RemediationEventRecord]:
    """Return all remediation history events ordered chronologically."""
    with database_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM remediation_events ORDER BY created_at ASC, rowid ASC;"
        ).fetchall()
    return [RemediationEventRecord.model_validate(dict(row)) for row in rows]


def update_remediation_event(*args: object, **kwargs: object) -> NoReturn:
    """Explicitly prohibit updating remediation events (append-only audit log)."""
    raise DatabaseError("remediation_events is append-only: UPDATE operations are prohibited.")


def delete_remediation_event(*args: object, **kwargs: object) -> NoReturn:
    """Explicitly prohibit deleting remediation events (append-only audit log)."""
    raise DatabaseError("remediation_events is append-only: DELETE operations are prohibited.")
