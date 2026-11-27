-- 003_audit_triggers.sql
-- Database-level immutability enforcement for append-only review_events.

CREATE TRIGGER IF NOT EXISTS trg_review_events_prevent_update
BEFORE UPDATE ON review_events
BEGIN
    SELECT RAISE(ABORT, 'review_events is append-only: UPDATE operations are prohibited');
END;

CREATE TRIGGER IF NOT EXISTS trg_review_events_prevent_delete
BEFORE DELETE ON review_events
BEGIN
    SELECT RAISE(ABORT, 'review_events is append-only: DELETE operations are prohibited');
END;
