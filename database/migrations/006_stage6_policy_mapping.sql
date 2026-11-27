-- PRAGMA_REBUILD_MODE
-- 006_stage6_policy_mapping.sql
-- Stage 6 extensions: policy versioning/metadata, policy_chunks table, expanded
-- obligation_policy_mapping with evidence verification & version history, and pipeline_runs details_json.

CREATE TABLE policies_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    source_type TEXT NOT NULL CHECK (
        source_type IN (
            'Policy',
            'Control',
            'POLICY',
            'CONTROL',
            'PROCEDURE',
            'STANDARD',
            'GUIDELINE',
            'OTHER'
        )
    ),
    section TEXT,
    control_id TEXT,
    title TEXT,
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    department TEXT,
    owner_role TEXT,
    status TEXT NOT NULL DEFAULT 'Active' CHECK (
        status IN ('Active', 'Inactive', 'Draft', 'Archived')
    ),
    policy_category TEXT,
    version_number INTEGER NOT NULL DEFAULT 1 CHECK (version_number >= 1),
    is_active_version INTEGER NOT NULL DEFAULT 1 CHECK (is_active_version IN (0, 1)),
    effective_date TEXT,
    last_reviewed_date TEXT,
    file_name TEXT,
    file_path TEXT,
    file_hash TEXT,
    control_objective TEXT,
    control_frequency TEXT,
    evidence_requirements TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

INSERT INTO policies_new (
    id, source, source_type, section, control_id, title,
    text, department, owner_role, status, created_at, updated_at
)
SELECT
    id, source, source_type, section, control_id, title,
    text, department, owner_role, status, created_at, updated_at
FROM policies;

DROP TABLE policies;
ALTER TABLE policies_new RENAME TO policies;

CREATE INDEX IF NOT EXISTS idx_policies_source_type
    ON policies(source_type);
CREATE INDEX IF NOT EXISTS idx_policies_active_version
    ON policies(source, is_active_version, version_number);
CREATE UNIQUE INDEX IF NOT EXISTS uq_policies_file_hash_version
    ON policies(file_hash, version_number)
    WHERE file_hash IS NOT NULL AND length(trim(file_hash)) > 0;

CREATE TABLE IF NOT EXISTS policy_chunks (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    policy_id TEXT NOT NULL REFERENCES policies(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    section_number TEXT,
    section_title TEXT,
    page_number INTEGER CHECK (page_number IS NULL OR page_number > 0),
    chunk_text TEXT NOT NULL CHECK (length(trim(chunk_text)) > 0),
    chunk_hash TEXT NOT NULL CHECK (length(trim(chunk_hash)) > 0),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    UNIQUE (policy_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_policy_id
    ON policy_chunks(policy_id);
CREATE INDEX IF NOT EXISTS idx_policy_chunks_hash
    ON policy_chunks(chunk_hash);

CREATE TABLE obligation_policy_mapping_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    obligation_id TEXT NOT NULL REFERENCES obligations(id) ON DELETE CASCADE,
    policy_id TEXT NOT NULL REFERENCES policies(id) ON DELETE CASCADE,
    chunk_id TEXT REFERENCES policy_chunks(id) ON DELETE SET NULL,
    policy_version INTEGER NOT NULL DEFAULT 1 CHECK (policy_version >= 1),
    section_reference TEXT,
    source_page_number INTEGER CHECK (source_page_number IS NULL OR source_page_number > 0),
    similarity_score REAL CHECK (
        similarity_score IS NULL
        OR (similarity_score >= 0.0 AND similarity_score <= 1.0)
    ),
    coverage_status TEXT CHECK (
        coverage_status IS NULL
        OR coverage_status IN (
            'Full',
            'Partial',
            'None',
            'Manual Check',
            'FULL_COVERAGE',
            'PARTIAL_COVERAGE',
            'NO_COVERAGE',
            'UNCLEAR',
            'NOT_APPLICABLE'
        )
    ),
    evidence_quote TEXT,
    evidence_verification_status TEXT NOT NULL DEFAULT 'Pending' CHECK (
        evidence_verification_status IN (
            'Pending',
            'EXACT_MATCH',
            'PROBABLE_MATCH',
            'UNVERIFIED',
            'MISSING_EVIDENCE'
        )
    ),
    evidence_similarity_score REAL CHECK (
        evidence_similarity_score IS NULL
        OR (evidence_similarity_score >= 0.0 AND evidence_similarity_score <= 1.0)
    ),
    mapping_reason TEXT,
    covered_components TEXT,
    uncovered_components TEXT,
    uncertainties TEXT,
    conflicting_evidence TEXT,
    requires_review INTEGER NOT NULL DEFAULT 0 CHECK (requires_review IN (0, 1)),
    mapping_version TEXT NOT NULL DEFAULT 'stage6_v1',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0),
    UNIQUE (obligation_id, policy_id, mapping_version)
);

INSERT INTO obligation_policy_mapping_new (
    id, obligation_id, policy_id, similarity_score, coverage_status,
    evidence_quote, mapping_reason, created_at, updated_at
)
SELECT
    id, obligation_id, policy_id, similarity_score, coverage_status,
    evidence_quote, mapping_reason, created_at, updated_at
FROM obligation_policy_mapping;

DROP TABLE obligation_policy_mapping;
ALTER TABLE obligation_policy_mapping_new RENAME TO obligation_policy_mapping;

CREATE INDEX IF NOT EXISTS idx_mapping_obligation_id
    ON obligation_policy_mapping(obligation_id);
CREATE INDEX IF NOT EXISTS idx_mapping_policy_id
    ON obligation_policy_mapping(policy_id);
CREATE INDEX IF NOT EXISTS idx_mapping_coverage_status
    ON obligation_policy_mapping(coverage_status);
CREATE INDEX IF NOT EXISTS idx_mapping_evidence_status
    ON obligation_policy_mapping(evidence_verification_status);

ALTER TABLE pipeline_runs ADD COLUMN details_json TEXT;
