-- PRAGMA_REBUILD_MODE
-- 008_stage8_action_plans.sql
-- Stage 8: Extend actions for structured remediation plans, due-date basis,
-- generation versioning, and add policy_amendment_drafts table.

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
    id, finding_id, action_description, department, owner_role,
    assigned_owner, suggested_due_date, approved_due_date,
    action_status, draft_amendment, approved_amendment,
    created_at, updated_at
)
SELECT
    id, finding_id, action_description, department, owner_role,
    assigned_owner, suggested_due_date, approved_due_date,
    action_status, draft_amendment, approved_amendment,
    created_at, updated_at
FROM actions;

DROP TABLE actions;
ALTER TABLE actions_new RENAME TO actions;

CREATE INDEX IF NOT EXISTS idx_actions_finding_id
    ON actions(finding_id);
CREATE INDEX IF NOT EXISTS idx_actions_status
    ON actions(action_status);
CREATE INDEX IF NOT EXISTS idx_actions_generation_status
    ON actions(generation_status);
CREATE INDEX IF NOT EXISTS idx_actions_current
    ON actions(finding_id, is_current);

CREATE TABLE IF NOT EXISTS policy_amendment_drafts (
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
    generation_version TEXT NOT NULL DEFAULT 'stage8_v1',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    idempotency_key TEXT,
    created_at TEXT NOT NULL CHECK (length(trim(created_at)) > 0),
    updated_at TEXT NOT NULL CHECK (length(trim(updated_at)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_amendments_finding_id
    ON policy_amendment_drafts(finding_id);
CREATE INDEX IF NOT EXISTS idx_amendments_policy_id
    ON policy_amendment_drafts(target_policy_id);
CREATE INDEX IF NOT EXISTS idx_amendments_current
    ON policy_amendment_drafts(finding_id, is_current);
