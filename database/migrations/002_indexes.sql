-- 002_indexes.sql
-- Targeted indexes for foreign keys, deduplication, and common filter columns.

CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_file_hash
    ON documents(file_hash)
    WHERE file_hash IS NOT NULL AND length(trim(file_hash)) > 0;

CREATE INDEX IF NOT EXISTS idx_documents_authority_status
    ON documents(authority, status);

CREATE INDEX IF NOT EXISTS idx_document_versions_document_id
    ON document_versions(document_id);

CREATE INDEX IF NOT EXISTS idx_clauses_document_id
    ON clauses(document_id);

CREATE INDEX IF NOT EXISTS idx_clauses_parent_clause_id
    ON clauses(parent_clause_id);

CREATE INDEX IF NOT EXISTS idx_clauses_clause_number
    ON clauses(clause_number);

CREATE INDEX IF NOT EXISTS idx_obligations_clause_id
    ON obligations(clause_id);

CREATE INDEX IF NOT EXISTS idx_obligations_citation_status
    ON obligations(citation_status);

CREATE INDEX IF NOT EXISTS idx_obligations_applicability_status
    ON obligations(applicability_status);

CREATE INDEX IF NOT EXISTS idx_policies_source_type
    ON policies(source_type);

CREATE INDEX IF NOT EXISTS idx_mapping_obligation_id
    ON obligation_policy_mapping(obligation_id);

CREATE INDEX IF NOT EXISTS idx_mapping_policy_id
    ON obligation_policy_mapping(policy_id);

CREATE INDEX IF NOT EXISTS idx_findings_obligation_id
    ON findings(obligation_id);

CREATE INDEX IF NOT EXISTS idx_findings_review_state
    ON findings(review_state);

CREATE INDEX IF NOT EXISTS idx_findings_severity
    ON findings(severity);

CREATE INDEX IF NOT EXISTS idx_finding_evidence_finding_id
    ON finding_evidence(finding_id);

CREATE INDEX IF NOT EXISTS idx_finding_evidence_mapping_id
    ON finding_evidence(mapping_id);

CREATE INDEX IF NOT EXISTS idx_actions_finding_id
    ON actions(finding_id);

CREATE INDEX IF NOT EXISTS idx_actions_status
    ON actions(action_status);

CREATE INDEX IF NOT EXISTS idx_review_events_finding_id
    ON review_events(finding_id);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_document_id
    ON pipeline_runs(document_id);
