"""Centralized SQLite connection management, transaction handling, and migrations."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from config.settings import get_settings
from utils.date_utils import utc_now_iso
from utils.exceptions import CopilotError, DatabaseError
from utils.logger import get_logger

try:
    from filelock import FileLock
except ImportError:  # pragma: no cover
    FileLock = None

logger = get_logger("database.db")

MIGRATIONS_DIR: Path = Path(__file__).resolve().parent / "migrations"
DEFAULT_BUSY_TIMEOUT_MS: int = 30_000


def get_database_path(db_path: Path | None = None) -> Path:
    """Return the resolved SQLite database file path."""
    if db_path is not None:
        return Path(db_path).resolve()
    return get_settings().database_path


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and WAL mode enabled."""
    resolved = get_database_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)

    try:
        conn = sqlite3.connect(
            str(resolved),
            timeout=DEFAULT_BUSY_TIMEOUT_MS / 1000.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(f"PRAGMA busy_timeout = {DEFAULT_BUSY_TIMEOUT_MS};")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn
    except sqlite3.Error as exc:
        logger.exception("Failed to connect to SQLite database at %s: %s", resolved, exc)
        raise DatabaseError(f"Failed to connect to database at {resolved}: {exc}") from exc


@contextmanager
def database_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager for read operations ensuring the SQLite connection is closed."""
    conn = get_connection(db_path)
    try:
        yield conn
    except sqlite3.Error as exc:
        logger.exception("Database read operation failed: %s", exc)
        raise DatabaseError(f"Database operation failed: {exc}") from exc
    finally:
        conn.close()


@contextmanager
def transaction(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager providing explicit BEGIN/COMMIT/ROLLBACK transaction boundaries."""
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.execute("COMMIT;")
    except Exception as exc:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
        except sqlite3.Error as rollback_exc:
            logger.error("Failed to rollback SQLite transaction: %s", rollback_exc)
        if isinstance(exc, CopilotError):
            raise
        if isinstance(exc, sqlite3.Error):
            logger.exception("SQLite transaction failed and was rolled back: %s", exc)
            raise DatabaseError(f"Database transaction failed: {exc}") from exc
        raise
    finally:
        conn.close()


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split a migration SQL script into complete executable SQLite statements."""
    statements: list[str] = []
    buffer_lines: list[str] = []

    for line in sql_text.splitlines(keepends=True):
        stripped = line.strip()
        if not buffer_lines and (not stripped or stripped.startswith("--")):
            continue
        buffer_lines.append(line)
        candidate = "".join(buffer_lines)
        if sqlite3.complete_statement(candidate):
            cleaned = candidate.strip()
            if cleaned:
                statements.append(cleaned)
            buffer_lines = []

    leftover = "".join(buffer_lines).strip()
    if leftover:
        raise DatabaseError(f"Incomplete SQL statement encountered in migration: {leftover[:120]}")

    return statements


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    """Create the schema_migrations tracking table if it does not yet exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        """
    )


def _get_applied_migrations(conn: sqlite3.Connection) -> set[str]:
    """Return the set of migration versions already recorded in schema_migrations."""
    rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version ASC;").fetchall()
    return {str(row["version"]) for row in rows}


def initialize_database(
    db_path: Path | None = None,
    migrations_dir: Path | None = None,
) -> Path:
    """Create the SQLite database if missing and apply any pending SQL migrations."""
    resolved_db = get_database_path(db_path)
    resolved_migrations_dir = (migrations_dir or MIGRATIONS_DIR).resolve()

    if not resolved_migrations_dir.is_dir():
        raise DatabaseError(f"Migrations directory does not exist: {resolved_migrations_dir}")

    migration_files = sorted(resolved_migrations_dir.glob("*.sql"))
    if not migration_files:
        raise DatabaseError(f"No migration files found in: {resolved_migrations_dir}")

    # Use cross-process file lock if available to serialize concurrent startup runs
    lock_file = resolved_db.parent / f"{resolved_db.stem}_migrations.lock"
    lock_ctx = FileLock(str(lock_file), timeout=60) if FileLock is not None else contextmanager(lambda: (yield))()

    with lock_ctx:
        with transaction(resolved_db) as conn:
            _ensure_migrations_table(conn)

        with database_connection(resolved_db) as conn:
            applied_versions = _get_applied_migrations(conn)

        for migration_file in migration_files:
            version = migration_file.stem.split("_", 1)[0]
            if version in applied_versions:
                continue

            sql_text = migration_file.read_text(encoding="utf-8")
            rebuild_mode = sql_text.lstrip().startswith("-- PRAGMA_REBUILD_MODE")
            statements = _split_sql_statements(sql_text)

            if rebuild_mode:
                conn = get_connection(resolved_db)
                try:
                    conn.execute("PRAGMA foreign_keys = OFF;")
                    conn.execute("PRAGMA legacy_alter_table = ON;")
                    conn.execute("BEGIN IMMEDIATE;")
                    # Atomic concurrency check inside transaction
                    is_applied = conn.execute(
                        "SELECT 1 FROM schema_migrations WHERE version = ?;",
                        (version,),
                    ).fetchone()
                    if is_applied:
                        conn.execute("COMMIT;")
                        applied_versions.add(version)
                        logger.info("Migration %s already applied by concurrent worker, skipping.", version)
                        continue

                    logger.info("Applying database migration %s (%s)...", version, migration_file.name)
                    for statement in statements:
                        conn.execute(statement)
                    fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
                    if fk_violations:
                        raise DatabaseError(
                            f"Foreign key check failed during migration {version}: {len(fk_violations)} violation(s)."
                        )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO schema_migrations (version, name, applied_at)
                        VALUES (?, ?, ?);
                        """,
                        (version, migration_file.name, utc_now_iso()),
                    )
                    conn.execute("COMMIT;")
                    applied_versions.add(version)
                    logger.info("Applied database migration %s successfully.", version)
                except Exception as exc:
                    try:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK;")
                    except sqlite3.Error:
                        pass
                    if isinstance(exc, DatabaseError):
                        raise
                    raise DatabaseError(f"Migration {version} failed: {exc}") from exc
                finally:
                    try:
                        conn.execute("PRAGMA legacy_alter_table = OFF;")
                        conn.execute("PRAGMA foreign_keys = ON;")
                    except sqlite3.Error:
                        pass
                    conn.close()
            else:
                with transaction(resolved_db) as conn:
                    # Atomic concurrency check inside transaction
                    is_applied = conn.execute(
                        "SELECT 1 FROM schema_migrations WHERE version = ?;",
                        (version,),
                    ).fetchone()
                    if is_applied:
                        applied_versions.add(version)
                        logger.info("Migration %s already applied by concurrent worker, skipping.", version)
                        continue

                    logger.info("Applying database migration %s (%s)...", version, migration_file.name)
                    for statement in statements:
                        conn.execute(statement)
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO schema_migrations (version, name, applied_at)
                        VALUES (?, ?, ?);
                        """,
                        (version, migration_file.name, utc_now_iso()),
                    )
                    applied_versions.add(version)
                    logger.info("Applied database migration %s successfully.", version)

    return resolved_db


init_database = initialize_database
