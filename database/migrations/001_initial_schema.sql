-- 001_initial_schema.sql
-- Initial relational schema for AI Regulatory Change & Compliance Copilot.

CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    entity_type TEXT NOT NULL CHECK (
        entity_type IN (
            'Bank',
            'NBFC',
            'Insurance Company',
            'Securities Intermediary',
            'Other Regulated Entity'
        )
    ),
    industry TEXT,
    regulatory_jurisdictions TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    authority TEXT NOT NULL CHECK (
        authority IN ('RBI', 'SEBI', 'IRDAI', 'MeitY', 'Other')
    ),
    document_type TEXT,
    reference_number TEXT,
    publication_date TEXT,
    effective_date TEXT,
    source_url TEXT,
    file_name TEXT NOT NULL CHECK (length(trim(file_name)) > 0),
    file_path TEXT NOT NULL CHECK (length(trim(file_path)) > 0),
    file_hash TEXT,
    version_number INTEGER NOT NULL DEFAULT 1 CHECK (version_number >= 1),
    status TEXT NOT NULL DEFAULT 'Uploaded' CHECK (
        status IN ('Uploaded', 'Processing', 'Processed', 'Failed', 'Archived')
    ),
    uploaded_at TEXT NOT NULL CHECK (length(trim(uploaded_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS document_versions (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    file_path TEXT NOT NULL CHECK (length(trim(file_path)) > 0),
    file_hash TEXT,
    uploaded_at TEXT NOT NULL CHECK (length(trim(uploaded_at)) > 0),
    change_description TEXT,
    UNIQUE (document_id, version_number)
);

CREATE TABLE IF NOT EXISTS clauses (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    parent_clause_id TEXT REFERENCES clauses(id) ON DELETE CASCADE,
    clause_number TEXT,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    clause_text TEXT NOT NULL CHECK (length(trim(clause_text)) > 0),
    clause_type TEXT,
    extraction_method TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0)
);

CREATE TABLE IF NOT EXISTS obligations (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    clause_id TEXT NOT NULL REFERENCES clauses(id) ON DELETE CASCADE,
    requirement TEXT NOT NULL CHECK (length(trim(requirement)) > 0),
    obligation_type TEXT NOT NULL CHECK (obligation_type IN ('Mandatory', 'Advisory')),
    applicable_entity TEXT,
    applicability_conditions TEXT,
    applicability_status TEXT NOT NULL DEFAULT 'Requires Review' CHECK (
        applicability_status IN ('Applicable', 'Not Applicable', 'Requires Review')
    ),
    deadline_text TEXT,
    deadline_date TEXT,
    responsible_function TEXT,
    source_quote TEXT NOT NULL CHECK (length(trim(source_quote)) > 0),
    citation_status TEXT NOT NULL DEFAULT 'Pending' CHECK (
        citation_status IN ('Pending', 'Exact Match', 'Probable Match', 'Unverified')
    ),
    citation_match_score REAL CHECK (
        citation_match_score IS NULL
        OR (citation_match_score >= 0.0 AND citation_match_score <= 1.0)
    ),
    ambiguity_flag INTEGER NOT NULL DEFAULT 0 CHECK (ambiguity_flag IN (0, 1)),
    extraction_version TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS policies (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    source_type TEXT NOT NULL CHECK (source_type IN ('Policy', 'Control')),
    section TEXT,
    control_id TEXT,
    title TEXT,
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    department TEXT,
    owner_role TEXT,
    status TEXT NOT NULL DEFAULT 'Active' CHECK (
        status IN ('Active', 'Inactive', 'Draft', 'Archived')
    ),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS obligation_policy_mapping (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    obligation_id TEXT NOT NULL REFERENCES obligations(id) ON DELETE CASCADE,
    policy_id TEXT NOT NULL REFERENCES policies(id) ON DELETE CASCADE,
    similarity_score REAL CHECK (
        similarity_score IS NULL
        OR (similarity_score >= 0.0 AND similarity_score <= 1.0)
    ),
    coverage_status TEXT CHECK (
        coverage_status IS NULL
        OR coverage_status IN ('Full', 'Partial', 'None', 'Manual Check')
    ),
    evidence_quote TEXT,
    mapping_reason TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0),
    UNIQUE (obligation_id, policy_id)
);

CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    obligation_id TEXT NOT NULL REFERENCES obligations(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (
        status IN ('Compliant', 'Partial', 'Non-Compliant', 'No Policy', 'Manual Check')
    ),
    severity TEXT NOT NULL CHECK (
        severity IN ('Critical', 'High', 'Medium', 'Low')
    ),
    severity_score INTEGER CHECK (
        severity_score IS NULL OR (severity_score >= 0 AND severity_score <= 100)
    ),
    review_priority INTEGER NOT NULL DEFAULT 0 CHECK (review_priority >= 0),
    review_state TEXT NOT NULL DEFAULT 'Pending' CHECK (
        review_state IN ('Pending', 'Approved', 'Rejected', 'Requires Re-analysis')
    ),
    analysis_summary TEXT,
    rationale TEXT,
    ambiguity_flag INTEGER NOT NULL DEFAULT 0 CHECK (ambiguity_flag IN (0, 1)),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS finding_evidence (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    mapping_id TEXT REFERENCES obligation_policy_mapping(id) ON DELETE SET NULL,
    evidence_type TEXT NOT NULL CHECK (
        evidence_type IN ('Supporting', 'Contradictory', 'Regulatory', 'Internal Policy')
    ),
    evidence_text TEXT NOT NULL CHECK (length(trim(evidence_text)) > 0),
    evidence_source TEXT,
    relevance_score REAL CHECK (
        relevance_score IS NULL
        OR (relevance_score >= 0.0 AND relevance_score <= 1.0)
    ),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0)
);

CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    action_description TEXT NOT NULL CHECK (length(trim(action_description)) > 0),
    department TEXT,
    owner_role TEXT,
    assigned_owner TEXT,
    suggested_due_date TEXT,
    approved_due_date TEXT,
    action_status TEXT NOT NULL DEFAULT 'Draft' CHECK (
        action_status IN (
            'Draft',
            'Pending Approval',
            'Approved',
            'In Progress',
            'Completed',
            'Overdue',
            'Rejected'
        )
    ),
    draft_amendment TEXT,
    approved_amendment TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE TABLE IF NOT EXISTS review_events (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE RESTRICT,
    reviewer_id TEXT NOT NULL CHECK (length(trim(reviewer_id)) > 0),
    decision TEXT NOT NULL CHECK (
        decision IN ('Approve', 'Edit', 'Reject', 'Request Re-analysis')
    ),
    previous_state TEXT CHECK (
        previous_state IS NULL
        OR previous_state IN ('Pending', 'Approved', 'Rejected', 'Requires Re-analysis')
    ),
    new_state TEXT CHECK (
        new_state IS NULL
        OR new_state IN ('Pending', 'Approved', 'Rejected', 'Requires Re-analysis')
    ),
    old_value TEXT,
    new_value TEXT,
    comment TEXT,
    timestamp TEXT NOT NULL CHECK (length(trim(timestamp)) > 0)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    stage TEXT NOT NULL CHECK (length(trim(stage)) > 0),
    status TEXT NOT NULL CHECK (status IN ('Running', 'Completed', 'Failed')),
    started_at TEXT NOT NULL CHECK (length(trim(started_at)) > 0),
    completed_at TEXT,
    error_message TEXT,
    records_processed INTEGER NOT NULL DEFAULT 0 CHECK (records_processed >= 0)
);
