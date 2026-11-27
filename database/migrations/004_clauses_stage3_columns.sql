-- 004_clauses_stage3_columns.sql
-- Stage 3 additions to clauses for multi-page tracking, normalized text, and deterministic ordering.

ALTER TABLE clauses ADD COLUMN end_page INTEGER CHECK (end_page IS NULL OR end_page >= page_number);
ALTER TABLE clauses ADD COLUMN normalized_text TEXT;
ALTER TABLE clauses ADD COLUMN sequence_order INTEGER NOT NULL DEFAULT 0 CHECK (sequence_order >= 0);

CREATE INDEX IF NOT EXISTS idx_clauses_doc_sequence
    ON clauses(document_id, sequence_order);
