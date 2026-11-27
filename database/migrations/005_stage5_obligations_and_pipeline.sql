-- PRAGMA_REBUILD_MODE
-- 005_stage5_obligations_and_pipeline.sql
-- Stage 5 extensions: expanded obligation types/citation statuses, source page & deduplication fields,
-- clause_pages table for multi-page quotation resolution, and pipeline_runs extraction metrics.

CREATE TABLE obligations_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    clause_id TEXT NOT NULL REFERENCES clauses(id) ON DELETE CASCADE,
    requirement TEXT NOT NULL CHECK (length(trim(requirement)) > 0),
    obligation_type TEXT NOT NULL CHECK (
        obligation_type IN (
            'Mandatory',
            'Advisory',
            'Prohibition',
            'Conditional',
            'Reporting',
            'Procedural',
            'Non-Actionable',
            'Ambiguous'
        )
    ),
    regulatory_action TEXT,
    applicable_entity TEXT,
    applicability_conditions TEXT,
    applicability_status TEXT NOT NULL DEFAULT 'Requires Review' CHECK (
        applicability_status IN (
            'Applicable',
            'Not Applicable',
            'Requires Review',
            'EXPLICIT',
            'INFERRED',
            'UNKNOWN'
        )
    ),
    deadline_text TEXT,
    deadline_date TEXT,
    deadline_type TEXT NOT NULL DEFAULT 'NOT_SPECIFIED' CHECK (
        deadline_type IN (
            'FIXED_DATE',
            'RELATIVE',
            'RECURRING',
            'ONGOING',
            'EVENT_BASED',
            'NOT_SPECIFIED'
        )
    ),
    responsible_function TEXT,
    source_quote TEXT NOT NULL CHECK (
        citation_status = 'Missing Citation' OR length(trim(source_quote)) > 0
    ),
    citation_status TEXT NOT NULL DEFAULT 'Pending' CHECK (
        citation_status IN (
            'Pending',
            'Exact Match',
            'Probable Match',
            'Unverified',
            'Missing Citation'
        )
    ),
    citation_match_score REAL CHECK (
        citation_match_score IS NULL
        OR (citation_match_score >= 0.0 AND citation_match_score <= 1.0)
    ),
    source_page_number INTEGER CHECK (source_page_number IS NULL OR source_page_number > 0),
    ambiguity_flag INTEGER NOT NULL DEFAULT 0 CHECK (ambiguity_flag IN (0, 1)),
    ambiguity_reason TEXT,
    duplicate_flag INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_flag IN (0, 1)),
    duplicate_of TEXT REFERENCES obligations(id) ON DELETE SET NULL,
    idempotency_key TEXT,
    extraction_version TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

INSERT INTO obligations_new (
    id, clause_id, requirement, obligation_type, applicable_entity,
    applicability_conditions, applicability_status, deadline_text,
    deadline_date, responsible_function, source_quote, citation_status,
    citation_match_score, ambiguity_flag, extraction_version,
    created_at, updated_at
)
SELECT
    id, clause_id, requirement, obligation_type, applicable_entity,
    applicability_conditions, applicability_status, deadline_text,
    deadline_date, responsible_function, source_quote, citation_status,
    citation_match_score, ambiguity_flag, extraction_version,
    created_at, updated_at
FROM obligations;

DROP TABLE obligations;
ALTER TABLE obligations_new RENAME TO obligations;

CREATE INDEX IF NOT EXISTS idx_obligations_clause_id
    ON obligations(clause_id);
CREATE INDEX IF NOT EXISTS idx_obligations_citation_status
    ON obligations(citation_status);
CREATE INDEX IF NOT EXISTS idx_obligations_applicability_status
    ON obligations(applicability_status);
CREATE INDEX IF NOT EXISTS idx_obligations_type
    ON obligations(obligation_type);
CREATE UNIQUE INDEX IF NOT EXISTS uq_obligations_idempotency_key
    ON obligations(idempotency_key)
    WHERE idempotency_key IS NOT NULL AND length(trim(idempotency_key)) > 0;

CREATE TABLE pipeline_runs_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    stage TEXT NOT NULL CHECK (length(trim(stage)) > 0),
    status TEXT NOT NULL CHECK (
        status IN ('Running', 'Completed', 'Partially Completed', 'Failed')
    ),
    started_at TEXT NOT NULL CHECK (length(trim(started_at)) > 0),
    completed_at TEXT,
    error_message TEXT,
    records_processed INTEGER NOT NULL DEFAULT 0 CHECK (records_processed >= 0),
    clauses_processed INTEGER NOT NULL DEFAULT 0 CHECK (clauses_processed >= 0),
    obligations_extracted INTEGER NOT NULL DEFAULT 0 CHECK (obligations_extracted >= 0),
    exact_citations INTEGER NOT NULL DEFAULT 0 CHECK (exact_citations >= 0),
    probable_citations INTEGER NOT NULL DEFAULT 0 CHECK (probable_citations >= 0),
    unverified_citations INTEGER NOT NULL DEFAULT 0 CHECK (unverified_citations >= 0),
    ambiguous_obligations INTEGER NOT NULL DEFAULT 0 CHECK (ambiguous_obligations >= 0)
);

INSERT INTO pipeline_runs_new (
    id, document_id, stage, status, started_at, completed_at, error_message, records_processed
)
SELECT
    id, document_id, stage, status, started_at, completed_at, error_message, records_processed
FROM pipeline_runs;

DROP TABLE pipeline_runs;
ALTER TABLE pipeline_runs_new RENAME TO pipeline_runs;

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_document_id
    ON pipeline_runs(document_id);

CREATE TABLE IF NOT EXISTS clause_pages (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    clause_id TEXT NOT NULL REFERENCES clauses(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    page_text TEXT NOT NULL,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    UNIQUE (clause_id, page_number)
);

CREATE INDEX IF NOT EXISTS idx_clause_pages_clause_id
    ON clause_pages(clause_id);
CREATE INDEX IF NOT EXISTS idx_clause_pages_document_id
    ON clause_pages(document_id);
