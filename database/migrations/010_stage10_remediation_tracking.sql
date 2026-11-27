-- PRAGMA_REBUILD_MODE
-- 010_stage10_remediation_tracking.sql
-- Stage 10: Remediation Tracking, Evidence Collection, Verification & Closure

-- 1. Rebuild findings with separate Stage 10 finding-level remediation_status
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
    remediation_status TEXT NOT NULL DEFAULT 'NOT_STARTED' CHECK (
        remediation_status IN (
            'NOT_STARTED',
            'IN_PROGRESS',
            'REMEDIATION_COMPLETED',
            'CANCELLED'
        )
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
    review_priority_level, review_state, review_version, reviewed_by, reviewed_at,
    review_comment, acknowledged_limitations, analysis_summary, gap_description,
    rationale, applicability_status, citation_status, evidence_status,
    covered_components, missing_requirements, partial_requirements,
    decomposed_components, contradictions, uncertainties,
    severity_rationale, priority_rationale, ambiguity_flag,
    analysis_version, is_current, idempotency_key, created_at, updated_at
)
SELECT
    id, obligation_id, status, severity, severity_score, review_priority,
    review_priority_level, review_state, review_version, reviewed_by, reviewed_at,
    review_comment, acknowledged_limitations, analysis_summary, gap_description,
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
CREATE INDEX IF NOT EXISTS idx_findings_remediation_status
    ON findings(remediation_status);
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

-- 2. Rebuild actions with Stage 10 remediation lifecycle, assignment, due-date override,
--    closure metadata, and policy amendment verification linkage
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
            'BLOCKED',
            'PENDING_EVIDENCE',
            'EVIDENCE_SUBMITTED',
            'VERIFICATION_IN_PROGRESS',
            'REWORK_REQUIRED',
            'COMPLETED',
            'CANCELLED'
        )
    ),
    remediation_status TEXT NOT NULL DEFAULT 'NOT_STARTED' CHECK (
        remediation_status IN (
            'NOT_STARTED',
            'IN_PROGRESS',
            'BLOCKED',
            'PENDING_EVIDENCE',
            'EVIDENCE_SUBMITTED',
            'VERIFICATION_IN_PROGRESS',
            'REWORK_REQUIRED',
            'COMPLETED',
            'CANCELLED'
        )
    ),
    progress_percentage INTEGER NOT NULL DEFAULT 0 CHECK (progress_percentage >= 0 AND progress_percentage <= 100),
    started_at TEXT,
    expected_completion_date TEXT,
    actual_completion_date TEXT,
    last_progress_update TEXT,
    implementation_notes TEXT,
    blocker_summary TEXT,
    assigned_department TEXT,
    assigned_role TEXT,
    assigned_display_name TEXT,
    assigned_by TEXT,
    assigned_at TEXT,
    assignment_notes TEXT,
    assignment_version INTEGER NOT NULL DEFAULT 1 CHECK (assignment_version >= 1),
    remediation_version INTEGER NOT NULL DEFAULT 1 CHECK (remediation_version >= 1),
    remediation_due_date TEXT,
    due_date_change_reason TEXT,
    closure_decision TEXT CHECK (
        closure_decision IS NULL
        OR closure_decision IN ('CLOSED_VERIFIED', 'REOPENED', 'CLOSURE_REJECTED')
    ),
    closure_verification_summary TEXT,
    closure_notes TEXT,
    closed_by TEXT,
    closed_at TEXT,
    updated_policy_document_id TEXT REFERENCES policies(id) ON DELETE SET NULL,
    linked_amendment_id TEXT REFERENCES policy_amendment_drafts(id) ON DELETE SET NULL,
    amendment_verified_by TEXT,
    amendment_verified_at TEXT,
    amendment_verification_notes TEXT,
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
    action_status, review_state, review_version, execution_status,
    remediation_status, progress_percentage,
    approved_action_title, approved_action_description, approved_department,
    approved_owner_role, approved_due_date_type, approved_verification_criteria,
    reviewed_by, reviewed_at, review_comment, generation_status,
    manual_review_reason, generation_summary, assumptions,
    draft_amendment, approved_amendment, generation_version,
    is_current, idempotency_key, created_by_stage, created_at, updated_at
)
SELECT
    id, finding_id, action_title, action_description, action_reason,
    remediation_type, department, owner_role, assigned_owner, priority,
    regulatory_deadline, suggested_due_date, approved_due_date, due_date_basis,
    dependencies, verification_criteria, source_obligation_ids, source_policy_ids,
    action_status, review_state, review_version, execution_status,
    CASE
        WHEN execution_status IN ('IN_PROGRESS', 'COMPLETED', 'CANCELLED') THEN execution_status
        ELSE 'NOT_STARTED'
    END,
    CASE WHEN execution_status = 'COMPLETED' THEN 100 ELSE 0 END,
    approved_action_title, approved_action_description, approved_department,
    approved_owner_role, approved_due_date_type, approved_verification_criteria,
    reviewed_by, reviewed_at, review_comment, generation_status,
    manual_review_reason, generation_summary, assumptions,
    draft_amendment, approved_amendment, generation_version,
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
CREATE INDEX IF NOT EXISTS idx_actions_remediation_status
    ON actions(remediation_status);
CREATE INDEX IF NOT EXISTS idx_actions_generation_status
    ON actions(generation_status);
CREATE INDEX IF NOT EXISTS idx_actions_current
    ON actions(finding_id, is_current);

-- 3. Blocker history table preserving all blockers and resolutions per action
CREATE TABLE IF NOT EXISTS remediation_blockers (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    action_id TEXT NOT NULL REFERENCES actions(id) ON DELETE CASCADE,
    blocker_description TEXT NOT NULL CHECK (length(trim(blocker_description)) > 0),
    blocker_reason TEXT NOT NULL CHECK (length(trim(blocker_reason)) > 0),
    identified_at TEXT NOT NULL CHECK (length(trim(identified_at)) > 0),
    expected_resolution_date TEXT,
    is_resolved INTEGER NOT NULL DEFAULT 0 CHECK (is_resolved IN (0, 1)),
    resolution_description TEXT,
    resolved_by TEXT,
    resolved_at TEXT,
    created_by TEXT NOT NULL CHECK (length(trim(created_by)) > 0),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_remediation_blockers_action_id
    ON remediation_blockers(action_id);

-- 4. Evidence records with unique SHA256 file hash and independent verification fields
CREATE TABLE IF NOT EXISTS remediation_evidence (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    action_id TEXT NOT NULL REFERENCES actions(id) ON DELETE CASCADE,
    finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    linked_amendment_id TEXT REFERENCES policy_amendment_drafts(id) ON DELETE SET NULL,
    linked_policy_id TEXT REFERENCES policies(id) ON DELETE SET NULL,
    evidence_type TEXT NOT NULL CHECK (
        evidence_type IN (
            'POLICY_DOCUMENT',
            'UPDATED_PROCEDURE',
            'CONTROL_CONFIGURATION',
            'SYSTEM_SCREENSHOT',
            'SYSTEM_LOG',
            'AUDIT_REPORT',
            'TRAINING_RECORD',
            'APPROVAL_RECORD',
            'PROCESS_DOCUMENTATION',
            'OTHER'
        )
    ),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    original_file_name TEXT NOT NULL CHECK (length(trim(original_file_name)) > 0),
    stored_file_name TEXT NOT NULL CHECK (length(trim(stored_file_name)) > 0),
    file_path TEXT NOT NULL CHECK (length(trim(file_path)) > 0),
    file_hash TEXT NOT NULL CHECK (length(trim(file_hash)) > 0),
    mime_type TEXT NOT NULL CHECK (length(trim(mime_type)) > 0),
    file_size INTEGER NOT NULL CHECK (file_size > 0),
    submitted_by TEXT NOT NULL CHECK (length(trim(submitted_by)) > 0),
    submitted_at TEXT NOT NULL CHECK (length(trim(submitted_at)) > 0),
    evidence_status TEXT NOT NULL DEFAULT 'SUBMITTED' CHECK (
        evidence_status IN (
            'SUBMITTED',
            'UNDER_REVIEW',
            'ACCEPTED',
            'REJECTED',
            'ADDITIONAL_EVIDENCE_REQUIRED'
        )
    ),
    evidence_version INTEGER NOT NULL DEFAULT 1 CHECK (evidence_version >= 1),
    verification_notes TEXT,
    verified_by TEXT,
    verified_at TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_remediation_evidence_file_hash
    ON remediation_evidence(file_hash);
CREATE INDEX IF NOT EXISTS idx_remediation_evidence_action_id
    ON remediation_evidence(action_id);
CREATE INDEX IF NOT EXISTS idx_remediation_evidence_finding_id
    ON remediation_evidence(finding_id);
CREATE INDEX IF NOT EXISTS idx_remediation_evidence_status
    ON remediation_evidence(evidence_status);

-- 5. Explicit multi-action evidence linkage table
CREATE TABLE IF NOT EXISTS evidence_action_links (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    evidence_id TEXT NOT NULL REFERENCES remediation_evidence(id) ON DELETE CASCADE,
    action_id TEXT NOT NULL REFERENCES actions(id) ON DELETE CASCADE,
    relationship_description TEXT,
    created_by TEXT NOT NULL CHECK (length(trim(created_by)) > 0),
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    UNIQUE(evidence_id, action_id)
);

CREATE INDEX IF NOT EXISTS idx_evidence_action_links_action
    ON evidence_action_links(action_id);
CREATE INDEX IF NOT EXISTS idx_evidence_action_links_evidence
    ON evidence_action_links(evidence_id);

-- 6. Append-only remediation execution & verification audit history
CREATE TABLE IF NOT EXISTS remediation_events (
    id TEXT PRIMARY KEY CHECK (length(trim(id)) > 0),
    entity_type TEXT NOT NULL CHECK (
        entity_type IN ('ACTION', 'EVIDENCE', 'BLOCKER', 'FINDING', 'POLICY_AMENDMENT_LINK')
    ),
    entity_id TEXT NOT NULL CHECK (length(trim(entity_id)) > 0),
    action_id TEXT REFERENCES actions(id) ON DELETE RESTRICT,
    finding_id TEXT REFERENCES findings(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL CHECK (length(trim(event_type)) > 0),
    previous_status TEXT,
    new_status TEXT,
    old_value TEXT,
    new_value TEXT,
    actor_id TEXT NOT NULL CHECK (length(trim(actor_id)) > 0),
    actor_display_name TEXT,
    is_demo_identity INTEGER NOT NULL DEFAULT 0 CHECK (is_demo_identity IN (0, 1)),
    comment TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_remediation_events_entity
    ON remediation_events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_remediation_events_action
    ON remediation_events(action_id);
CREATE INDEX IF NOT EXISTS idx_remediation_events_finding
    ON remediation_events(finding_id);
CREATE INDEX IF NOT EXISTS idx_remediation_events_created_at
    ON remediation_events(created_at);

CREATE TRIGGER IF NOT EXISTS trg_remediation_events_prevent_update
BEFORE UPDATE ON remediation_events
BEGIN
    SELECT RAISE(ABORT, 'remediation_events is append-only: UPDATE operations are prohibited');
END;

CREATE TRIGGER IF NOT EXISTS trg_remediation_events_prevent_delete
BEFORE DELETE ON remediation_events
BEGIN
    SELECT RAISE(ABORT, 'remediation_events is append-only: DELETE operations are prohibited');
END;
