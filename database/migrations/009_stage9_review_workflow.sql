-- PRAGMA_REBUILD_MODE
-- 009_stage9_review_workflow.sql
-- Stage 9: Human Compliance Officer Review, Approval & Append-Only Audit Trail
-- Adds review_version (optimistic concurrency), separate reviewer-approved fields,
-- extended review states, execution_status, and generalized review_events audit logging.

-- 1. Rebuild findings with IN_REVIEW state, review_version, and review metadata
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
        review_state IN (
            'Pending',
            'In Review',
            'Approved',
            'Rejected',
            'Requires Re-analysis',
            'PENDING',
            'IN_REVIEW',
            'APPROVED',
            'REJECTED',
            'REQUIRES_REANALYSIS'
        )
    ),
    review_version INTEGER NOT NULL DEFAULT 1 CHECK (review_version >= 1),
    reviewed_by TEXT,
    reviewed_at TEXT,
    review_comment TEXT,
    acknowledged_limitations INTEGER NOT NULL DEFAULT 0 CHECK (acknowledged_limitations IN (0, 1)),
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
    review_priority_level, review_state, analysis_summary, gap_description,
    rationale, applicability_status, citation_status, evidence_status,
    covered_components, missing_requirements, partial_requirements,
    decomposed_components, contradictions, uncertainties,
    severity_rationale, priority_rationale, ambiguity_flag,
    analysis_version, is_current, idempotency_key, created_at, updated_at
)
SELECT
    id, obligation_id, status, severity, severity_score, review_priority,
    review_priority_level, review_state, analysis_summary, gap_description,
    rationale, applicability_status, citation_status, evidence_status,
    covered_components, missing_requirements, partial_requirements,
    decomposed_components, contradictions, uncertainties,
    severity_rationale, priority_rationale, ambiguity_flag,
    analysis_version, is_current, idempotency_key, created_at, updated_at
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

-- 2. Rebuild actions with Stage 9 review_state, review_version, execution_status,
--    and separate reviewer-approved columns (preserving AI suggestions verbatim)
CREATE TABLE actions_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    action_title TEXT,
    action_description TEXT NOT NULL CHECK (length(trim(action_description)) > 0),
    action_reason TEXT,
    remediation_type TEXT CHECK (
        remediation_type IS NULL
        OR remediation_type IN (
            'Policy Update',
            'Control Implementation',
            'Process Change',
            'Documentation',
            'Training',
            'Monitoring',
            'Other'
        )
    ),
    department TEXT,
    owner_role TEXT,
    assigned_owner TEXT,
    priority TEXT CHECK (
        priority IS NULL
        OR priority IN ('URGENT', 'HIGH', 'NORMAL', 'LOW', 'Urgent', 'High', 'Normal', 'Low', 'Critical', 'Medium')
    ),
    regulatory_deadline TEXT,
    suggested_due_date TEXT,
    approved_due_date TEXT,
    due_date_basis TEXT,
    dependencies TEXT,
    verification_criteria TEXT,
    source_obligation_ids TEXT,
    source_policy_ids TEXT,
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
    review_state TEXT NOT NULL DEFAULT 'PENDING_REVIEW' CHECK (
        review_state IN (
            'PENDING_REVIEW',
            'IN_REVIEW',
            'APPROVED',
            'REJECTED',
            'REVISION_REQUESTED',
            'Pending Review',
            'In Review',
            'Approved',
            'Rejected',
            'Revision Requested'
        )
    ),
    review_version INTEGER NOT NULL DEFAULT 1 CHECK (review_version >= 1),
    execution_status TEXT NOT NULL DEFAULT 'NOT_STARTED' CHECK (
        execution_status IN (
            'NOT_STARTED',
            'READY_FOR_EXECUTION',
            'IN_PROGRESS',
            'COMPLETED',
            'CANCELLED'
        )
    ),
    approved_action_title TEXT,
    approved_action_description TEXT,
    approved_department TEXT,
    approved_owner_role TEXT,
    approved_due_date_type TEXT CHECK (
        approved_due_date_type IS NULL
        OR approved_due_date_type IN ('REGULATORY_DEADLINE', 'INTERNAL_TARGET')
    ),
    approved_verification_criteria TEXT,
    reviewed_by TEXT,
    reviewed_at TEXT,
    review_comment TEXT,
    generation_status TEXT NOT NULL DEFAULT 'Draft' CHECK (
        generation_status IN (
            'Draft',
            'Manual Review Required',
            'Generation Failed',
            'Skipped - Not Applicable',
            'Skipped - Compliant'
        )
    ),
    manual_review_reason TEXT,
    generation_summary TEXT,
    assumptions TEXT,
    draft_amendment TEXT,
    approved_amendment TEXT,
    generation_version TEXT NOT NULL DEFAULT 'stage8_v1',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    idempotency_key TEXT,
    created_by_stage TEXT NOT NULL DEFAULT 'ACTION_GENERATION',
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

INSERT INTO actions_new (
    id, finding_id, action_title, action_description, action_reason,
    remediation_type, department, owner_role, assigned_owner, priority,
    regulatory_deadline, suggested_due_date, approved_due_date, due_date_basis,
    dependencies, verification_criteria, source_obligation_ids, source_policy_ids,
    action_status, generation_status, manual_review_reason, generation_summary,
    assumptions, draft_amendment, approved_amendment, generation_version,
    is_current, idempotency_key, created_by_stage, created_at, updated_at
)
SELECT
    id, finding_id, action_title, action_description, action_reason,
    remediation_type, department, owner_role, assigned_owner, priority,
    regulatory_deadline, suggested_due_date, approved_due_date, due_date_basis,
    dependencies, verification_criteria, source_obligation_ids, source_policy_ids,
    action_status, generation_status, manual_review_reason, generation_summary,
    assumptions, draft_amendment, approved_amendment, generation_version,
    is_current, idempotency_key, created_by_stage, created_at, updated_at
FROM actions;

DROP TABLE actions;
ALTER TABLE actions_new RENAME TO actions;

CREATE INDEX IF NOT EXISTS idx_actions_finding_id
    ON actions(finding_id);
CREATE INDEX IF NOT EXISTS idx_actions_status
    ON actions(action_status);
CREATE INDEX IF NOT EXISTS idx_actions_review_state
    ON actions(review_state);
CREATE INDEX IF NOT EXISTS idx_actions_generation_status
    ON actions(generation_status);
CREATE INDEX IF NOT EXISTS idx_actions_current
    ON actions(finding_id, is_current);

-- 3. Rebuild policy_amendment_drafts with Stage 9 review_state, review_version,
--    and separate reviewer-approved fields (preserving AI proposed_wording verbatim)
CREATE TABLE policy_amendment_drafts_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    action_id TEXT REFERENCES actions(id) ON DELETE SET NULL,
    target_policy_id TEXT REFERENCES policies(id) ON DELETE SET NULL,
    amendment_title TEXT NOT NULL CHECK (length(trim(amendment_title)) > 0),
    amendment_type TEXT NOT NULL CHECK (
        amendment_type IN (
            'NEW_POLICY_SECTION',
            'ADD_CLAUSE',
            'MODIFY_EXISTING_CLAUSE',
            'CLARIFY_EXISTING_REQUIREMENT',
            'NO_AMENDMENT_REQUIRED',
            'MANUAL_REVIEW_REQUIRED'
        )
    ),
    target_section TEXT,
    existing_wording TEXT,
    proposed_wording TEXT,
    amendment_rationale TEXT NOT NULL CHECK (length(trim(amendment_rationale)) > 0),
    regulatory_reference TEXT,
    evidence_references TEXT,
    assumptions TEXT,
    review_notes TEXT,
    generation_status TEXT NOT NULL DEFAULT 'Draft' CHECK (
        generation_status IN (
            'Draft',
            'Manual Review Required',
            'Generation Failed',
            'No Amendment Required'
        )
    ),
    review_state TEXT NOT NULL DEFAULT 'PENDING_REVIEW' CHECK (
        review_state IN (
            'PENDING_REVIEW',
            'IN_REVIEW',
            'APPROVED',
            'REJECTED',
            'REVISION_REQUESTED',
            'Pending Review',
            'In Review',
            'Approved',
            'Rejected',
            'Revision Requested'
        )
    ),
    review_version INTEGER NOT NULL DEFAULT 1 CHECK (review_version >= 1),
    approved_amendment_title TEXT,
    approved_target_section TEXT,
    approved_wording TEXT,
    reviewer_comments TEXT,
    reviewed_by TEXT,
    reviewed_at TEXT,
    generation_version TEXT NOT NULL DEFAULT 'stage8_v1',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    idempotency_key TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

INSERT INTO policy_amendment_drafts_new (
    id, finding_id, action_id, target_policy_id, amendment_title, amendment_type,
    target_section, existing_wording, proposed_wording, amendment_rationale,
    regulatory_reference, evidence_references, assumptions, review_notes,
    generation_status, generation_version, is_current, idempotency_key,
    created_at, updated_at
)
SELECT
    id, finding_id, action_id, target_policy_id, amendment_title, amendment_type,
    target_section, existing_wording, proposed_wording, amendment_rationale,
    regulatory_reference, evidence_references, assumptions, review_notes,
    generation_status, generation_version, is_current, idempotency_key,
    created_at, updated_at
FROM policy_amendment_drafts;

DROP TABLE policy_amendment_drafts;
ALTER TABLE policy_amendment_drafts_new RENAME TO policy_amendment_drafts;

CREATE INDEX IF NOT EXISTS idx_amendments_finding_id
    ON policy_amendment_drafts(finding_id);
CREATE INDEX IF NOT EXISTS idx_amendments_policy_id
    ON policy_amendment_drafts(target_policy_id);
CREATE INDEX IF NOT EXISTS idx_amendments_review_state
    ON policy_amendment_drafts(review_state);
CREATE INDEX IF NOT EXISTS idx_amendments_current
    ON policy_amendment_drafts(finding_id, is_current);

-- 4. Rebuild review_events to support FINDINGS, ACTIONS, and POLICY_AMENDMENTS,
--    demo identity metadata, and re-attach append-only audit triggers.
CREATE TABLE review_events_new (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    entity_type TEXT NOT NULL DEFAULT 'FINDING' CHECK (
        entity_type IN ('FINDING', 'ACTION', 'POLICY_AMENDMENT')
    ),
    entity_id TEXT NOT NULL CHECK (length(trim(entity_id)) > 0),
    finding_id TEXT REFERENCES findings(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL DEFAULT 'REVIEW_DECISION',
    reviewer_id TEXT NOT NULL CHECK (length(trim(reviewer_id)) > 0),
    reviewer_display_name TEXT,
    is_demo_identity INTEGER NOT NULL DEFAULT 0 CHECK (is_demo_identity IN (0, 1)),
    decision TEXT NOT NULL CHECK (
        decision IN (
            'Approve',
            'Edit',
            'Reject',
            'Request Re-analysis',
            'Start Review',
            'Request Revision',
            'Mark Reanalysis Completed',
            'START_REVIEW',
            'APPROVE',
            'EDIT',
            'REJECT',
            'REQUEST_REANALYSIS',
            'REQUEST_REVISION',
            'MARK_REANALYSIS_COMPLETED'
        )
    ),
    previous_state TEXT,
    new_state TEXT,
    old_value TEXT,
    new_value TEXT,
    comment TEXT,
    generation_version TEXT,
    timestamp TEXT NOT NULL CHECK (length(trim(timestamp)) > 0)
);

INSERT INTO review_events_new (
    id, entity_type, entity_id, finding_id, event_type,
    reviewer_id, decision, previous_state, new_state,
    old_value, new_value, comment, timestamp
)
SELECT
    id, 'FINDING', finding_id, finding_id, 'REVIEW_DECISION',
    reviewer_id, decision, previous_state, new_state,
    old_value, new_value, comment, timestamp
FROM review_events;

DROP TABLE review_events;
ALTER TABLE review_events_new RENAME TO review_events;

CREATE INDEX IF NOT EXISTS idx_review_events_finding_id
    ON review_events(finding_id);
CREATE INDEX IF NOT EXISTS idx_review_events_entity
    ON review_events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_review_events_reviewer
    ON review_events(reviewer_id);
CREATE INDEX IF NOT EXISTS idx_review_events_timestamp
    ON review_events(timestamp);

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
