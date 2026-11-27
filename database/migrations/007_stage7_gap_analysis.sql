-- PRAGMA_REBUILD_MODE
-- 007_stage7_gap_analysis.sql
-- Stage 7: Extend findings and finding_evidence for requirement decomposition,
-- deterministic severity & independent review priority, historical tracking,
-- and complete multi-source evidence traceability.

CREATE TABLE findings_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    obligation_id TEXT NOT NULL REFERENCES obligations(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (
        status IN (
            'Compliant',
            'Partial',
            'Non-Compliant',
            'No Policy',
            'Manual Check',
            'Not Applicable'
        )
    ),
    severity TEXT NOT NULL CHECK (
        severity IN ('Critical', 'High', 'Medium', 'Low')
    ),
    severity_score INTEGER CHECK (
        severity_score IS NULL OR (severity_score >= 0 AND severity_score <= 100)
    ),
    review_priority INTEGER NOT NULL DEFAULT 0 CHECK (review_priority >= 0),
    review_priority_level TEXT NOT NULL DEFAULT 'Low' CHECK (
        review_priority_level IN ('URGENT', 'HIGH', 'NORMAL', 'LOW', 'Urgent', 'High', 'Normal', 'Low')
    ),
    review_state TEXT NOT NULL DEFAULT 'Pending' CHECK (
        review_state IN ('Pending', 'Approved', 'Rejected', 'Requires Re-analysis')
    ),
    analysis_summary TEXT,
    gap_description TEXT,
    rationale TEXT,
    applicability_status TEXT,
    citation_status TEXT,
    evidence_status TEXT,
    covered_components TEXT,
    missing_requirements TEXT,
    partial_requirements TEXT,
    decomposed_components TEXT,
    contradictions TEXT,
    uncertainties TEXT,
    severity_rationale TEXT,
    priority_rationale TEXT,
    ambiguity_flag INTEGER NOT NULL DEFAULT 0 CHECK (ambiguity_flag IN (0, 1)),
    analysis_version TEXT NOT NULL DEFAULT 'stage7_v1',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    idempotency_key TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

INSERT INTO findings_new (
    id, obligation_id, status, severity, severity_score, review_priority,
    review_state, analysis_summary, rationale, ambiguity_flag, created_at, updated_at
)
SELECT
    id, obligation_id, status, severity, severity_score, review_priority,
    review_state, analysis_summary, rationale, ambiguity_flag, created_at, updated_at
FROM findings;

DROP TABLE findings;
ALTER TABLE findings_new RENAME TO findings;

CREATE INDEX IF NOT EXISTS idx_findings_obligation_id
    ON findings(obligation_id);
CREATE INDEX IF NOT EXISTS idx_findings_review_state
    ON findings(review_state);
CREATE INDEX IF NOT EXISTS idx_findings_severity
    ON findings(severity);
CREATE INDEX IF NOT EXISTS idx_findings_status
    ON findings(status);
CREATE INDEX IF NOT EXISTS idx_findings_priority_level
    ON findings(review_priority_level);
CREATE INDEX IF NOT EXISTS idx_findings_current
    ON findings(obligation_id, is_current);
CREATE UNIQUE INDEX IF NOT EXISTS uq_findings_obligation_version_current
    ON findings(obligation_id, analysis_version)
    WHERE is_current = 1;

CREATE TABLE finding_evidence_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    mapping_id TEXT REFERENCES obligation_policy_mapping(id) ON DELETE SET NULL,
    evidence_type TEXT NOT NULL CHECK (
        evidence_type IN (
            'Supporting',
            'Contradictory',
            'Regulatory',
            'Internal Policy',
            'REGULATORY_SOURCE',
            'REGULATORY_CLAUSE',
            'INTERNAL_POLICY',
            'INTERNAL_CONTROL',
            'MAPPING_ANALYSIS'
        )
    ),
    source_id TEXT,
    source_reference TEXT,
    evidence_text TEXT NOT NULL CHECK (length(trim(evidence_text)) > 0),
    evidence_source TEXT,
    verification_status TEXT,
    page_number INTEGER CHECK (page_number IS NULL OR page_number > 0),
    relevance_score REAL CHECK (
        relevance_score IS NULL
        OR (relevance_score >= 0.0 AND relevance_score <= 1.0)
    ),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0)
);

INSERT INTO finding_evidence_new (
    id, finding_id, mapping_id, evidence_type, evidence_text,
    evidence_source, relevance_score, created_at
)
SELECT
    id, finding_id, mapping_id, evidence_type, evidence_text,
    evidence_source, relevance_score, created_at
FROM finding_evidence;

DROP TABLE finding_evidence;
ALTER TABLE finding_evidence_new RENAME TO finding_evidence;

CREATE INDEX IF NOT EXISTS idx_finding_evidence_finding_id
    ON finding_evidence(finding_id);
CREATE INDEX IF NOT EXISTS idx_finding_evidence_mapping_id
    ON finding_evidence(mapping_id);
CREATE INDEX IF NOT EXISTS idx_finding_evidence_type
    ON finding_evidence(evidence_type);
