# Entity-Relationship Diagram — AI Regulatory Change & Compliance Copilot

```mermaid
erDiagram
    organizations {
        TEXT id PK
        TEXT name
        TEXT entity_type
        TEXT industry
        TEXT regulatory_jurisdictions
        TEXT created_at
        TEXT updated_at
    }

    documents {
        TEXT id PK
        TEXT title
        TEXT authority
        TEXT document_type
        TEXT reference_number
        TEXT publication_date
        TEXT effective_date
        TEXT source_url
        TEXT file_name
        TEXT file_path
        TEXT file_hash
        INTEGER version_number
        TEXT status
        TEXT uploaded_at
        TEXT updated_at
    }

    document_versions {
        TEXT id PK
        TEXT document_id FK
        INTEGER version_number
        TEXT file_path
        TEXT file_hash
        TEXT uploaded_at
        TEXT change_description
    }

    clauses {
        TEXT id PK
        TEXT document_id FK
        TEXT parent_clause_id FK
        TEXT clause_number
        INTEGER page_number
        TEXT clause_text
        TEXT clause_type
        TEXT extraction_method
        TEXT created_at
    }

    obligations {
        TEXT id PK
        TEXT clause_id FK
        TEXT requirement
        TEXT obligation_type
        TEXT applicable_entity
        TEXT applicability_conditions
        TEXT applicability_status
        TEXT deadline_text
        TEXT deadline_date
        TEXT responsible_function
        TEXT source_quote
        TEXT citation_status
        REAL citation_match_score
        INTEGER ambiguity_flag
        TEXT extraction_version
        TEXT created_at
        TEXT updated_at
    }

    policies {
        TEXT id PK
        TEXT source
        TEXT source_type
        TEXT section
        TEXT control_id
        TEXT title
        TEXT text
        TEXT department
        TEXT owner_role
        TEXT status
        TEXT created_at
        TEXT updated_at
    }

    obligation_policy_mapping {
        TEXT id PK
        TEXT obligation_id FK
        TEXT policy_id FK
        REAL similarity_score
        TEXT coverage_status
        TEXT evidence_quote
        TEXT mapping_reason
        TEXT created_at
        TEXT updated_at
    }

    findings {
        TEXT id PK
        TEXT obligation_id FK
        TEXT status
        TEXT severity
        INTEGER severity_score
        INTEGER review_priority
        TEXT review_state
        TEXT analysis_summary
        TEXT rationale
        INTEGER ambiguity_flag
        TEXT created_at
        TEXT updated_at
    }

    finding_evidence {
        TEXT id PK
        TEXT finding_id FK
        TEXT mapping_id FK
        TEXT evidence_type
        TEXT evidence_text
        TEXT evidence_source
        REAL relevance_score
        TEXT created_at
    }

    actions {
        TEXT id PK
        TEXT finding_id FK
        TEXT action_description
        TEXT department
        TEXT owner_role
        TEXT assigned_owner
        TEXT suggested_due_date
        TEXT approved_due_date
        TEXT action_status
        TEXT draft_amendment
        TEXT approved_amendment
        TEXT created_at
        TEXT updated_at
    }

    review_events {
        TEXT id PK
        TEXT finding_id FK
        TEXT reviewer_id
        TEXT decision
        TEXT previous_state
        TEXT new_state
        TEXT old_value
        TEXT new_value
        TEXT comment
        TEXT timestamp
    }

    pipeline_runs {
        TEXT id PK
        TEXT document_id FK
        TEXT stage
        TEXT status
        TEXT started_at
        TEXT completed_at
        TEXT error_message
        INTEGER records_processed
    }

    documents ||--o{ document_versions : "has revisions"
    documents ||--o{ pipeline_runs : "tracked by"
    documents ||--o{ clauses : "contains"
    clauses ||--o{ clauses : "parent of"
    clauses ||--o{ obligations : "yields"
    obligations ||--o{ obligation_policy_mapping : "mapped via"
    policies ||--o{ obligation_policy_mapping : "addresses"
    obligations ||--o{ findings : "evaluated in"
    findings ||--o{ finding_evidence : "supported by"
    obligation_policy_mapping ||--o{ finding_evidence : "optionally links"
    findings ||--o{ actions : "remediated by"
    findings ||--o{ review_events : "audited by"
```
