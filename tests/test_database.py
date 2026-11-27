"""Comprehensive Stage 2 SQLite database, migration, and repository tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from database.db import (
    database_connection,
    get_connection,
    initialize_database,
    transaction,
)
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionCreate,
    ActionStatus,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    DocumentStatus,
    DocumentVersionCreate,
    EntityType,
    EvidenceType,
    FindingCreate,
    FindingEvidenceCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    OrganizationCreate,
    PipelineRunCreate,
    PipelineRunStatus,
    PolicyCreate,
    PolicySourceType,
    ReviewDecision,
    ReviewEventCreate,
    ReviewState,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError

EXPECTED_TABLES = {
    "organizations",
    "documents",
    "document_versions",
    "clauses",
    "obligations",
    "policies",
    "obligation_policy_mapping",
    "findings",
    "finding_evidence",
    "actions",
    "review_events",
    "pipeline_runs",
    "schema_migrations",
}


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    """Create and initialize a temporary isolated SQLite database per test."""
    db_path = tmp_path / "nested_dir" / "test_regulatory_compliance.db"
    initialize_database(db_path=db_path)
    return db_path


@pytest.fixture()
def sample_document(temp_db: Path):
    """Insert and return a sample regulatory document record."""
    return doc_repo.insert_document(
        DocumentCreate(
            title="Master Direction on Know Your Customer (KYC)",
            authority=Authority.RBI,
            document_type="Master Direction",
            reference_number="RBI/DBR/2015-16/18",
            publication_date="2016-02-25",
            effective_date="2016-02-25",
            file_name="rbi_kyc_master_direction.pdf",
            file_path="data/circulars/rbi_kyc_master_direction.pdf",
            file_hash="sha256_abc123",
        ),
        db_path=temp_db,
    )


@pytest.fixture()
def sample_clause(temp_db: Path, sample_document):
    """Insert and return a sample clause record linked to sample_document."""
    return doc_repo.insert_clause(
        ClauseCreate(
            document_id=sample_document.id,
            clause_number="4.1",
            page_number=12,
            clause_text="Regulated Entities shall undertake Customer Due Diligence.",
            clause_type="Directive",
            extraction_method="pymupdf",
        ),
        db_path=temp_db,
    )


@pytest.fixture()
def sample_obligation(temp_db: Path, sample_clause):
    """Insert and return a sample obligation record linked to sample_clause."""
    return obligation_repo.insert_obligation(
        ObligationCreate(
            clause_id=sample_clause.id,
            requirement="Regulated entities must perform Customer Due Diligence before onboarding.",
            obligation_type=ObligationType.MANDATORY,
            applicable_entity="Bank",
            responsible_function="Compliance & Onboarding",
            source_quote="Regulated Entities shall undertake Customer Due Diligence.",
        ),
        db_path=temp_db,
    )


@pytest.fixture()
def sample_finding(temp_db: Path, sample_obligation):
    """Insert and return a sample finding record linked to sample_obligation."""
    return finding_repo.insert_finding(
        FindingCreate(
            obligation_id=sample_obligation.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=80,
            review_priority=1,
            analysis_summary="Onboarding policy covers standard KYC but lacks periodic refresh timeline.",
            rationale="Section 3.2 omits high-risk customer review intervals.",
        ),
        db_path=temp_db,
    )


def test_database_initializes_and_is_idempotent(tmp_path: Path) -> None:
    """1 & 2. Database initializes cleanly and repeated initialization is idempotent."""
    db_path = tmp_path / "db_dir" / "regulatory_compliance.db"
    result_first = initialize_database(db_path=db_path)
    assert result_first == db_path.resolve()
    assert db_path.is_file()

    with database_connection(db_path) as conn:
        first_migrations = conn.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version ASC;"
        ).fetchall()

    # Run initialization a second time
    initialize_database(db_path=db_path)
    with database_connection(db_path) as conn:
        second_migrations = conn.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version ASC;"
        ).fetchall()

    assert len(first_migrations) == 10
    assert [tuple(r) for r in first_migrations] == [tuple(r) for r in second_migrations]


def test_all_expected_tables_exist(temp_db: Path) -> None:
    """3. All expected schema and migration tables exist."""
    with database_connection(temp_db) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
    actual_tables = {row["name"] for row in rows}
    assert EXPECTED_TABLES.issubset(actual_tables)


def test_foreign_keys_enabled_and_enforced(temp_db: Path) -> None:
    """4 & 5. Foreign keys are enabled per connection and invalid FK references fail."""
    with database_connection(temp_db) as conn:
        fk_enabled = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert fk_enabled == 1
    assert str(journal_mode).lower() == "wal"

    missing_doc_id = generate_uuid()
    with pytest.raises(DatabaseError):
        doc_repo.insert_clause(
            ClauseCreate(
                document_id=missing_doc_id,
                clause_number="1.0",
                page_number=1,
                clause_text="Orphan clause should be rejected.",
            ),
            db_path=temp_db,
        )

    missing_clause_id = generate_uuid()
    with pytest.raises(DatabaseError):
        obligation_repo.insert_obligation(
            ObligationCreate(
                clause_id=missing_clause_id,
                requirement="Orphan obligation",
                obligation_type=ObligationType.MANDATORY,
                source_quote="Orphan quote",
            ),
            db_path=temp_db,
        )


def test_document_insertion_lookup_dedup_and_status_update(temp_db: Path, sample_document) -> None:
    """6. Documents can be inserted, queried, updated, and deduplicated by hash."""
    fetched = doc_repo.get_document_by_id(sample_document.id, db_path=temp_db)
    assert fetched is not None
    assert fetched.title == sample_document.title
    assert fetched.status == DocumentStatus.UPLOADED

    by_hash = doc_repo.find_document_by_hash("sha256_abc123", db_path=temp_db)
    assert by_hash is not None
    assert by_hash.id == sample_document.id

    # Duplicate hash must be rejected
    with pytest.raises(DatabaseError):
        doc_repo.insert_document(
            DocumentCreate(
                title="Another Title With Same File",
                authority=Authority.RBI,
                file_name="duplicate.pdf",
                file_path="data/circulars/duplicate.pdf",
                file_hash="sha256_abc123",
            ),
            db_path=temp_db,
        )

    # Identical title with a different hash must be allowed
    second = doc_repo.insert_document(
        DocumentCreate(
            title=sample_document.title,
            authority=Authority.RBI,
            file_name="rbi_kyc_v2.pdf",
            file_path="data/circulars/rbi_kyc_v2.pdf",
            file_hash="sha256_different_hash",
        ),
        db_path=temp_db,
    )
    assert second.id != sample_document.id
    assert len(doc_repo.get_all_documents(db_path=temp_db)) == 2

    updated = doc_repo.update_document_status(
        sample_document.id, DocumentStatus.PROCESSED, db_path=temp_db
    )
    assert updated.status == DocumentStatus.PROCESSED


def test_hierarchical_clauses_linked_to_document(temp_db: Path, sample_document) -> None:
    """7. Hierarchical clauses (4 -> 4.1 -> 4.1(a)) link cleanly to documents."""
    root = doc_repo.insert_clause(
        ClauseCreate(
            document_id=sample_document.id,
            clause_number="4",
            page_number=10,
            clause_text="Customer Identification Procedure",
        ),
        db_path=temp_db,
    )
    child = doc_repo.insert_clause(
        ClauseCreate(
            document_id=sample_document.id,
            parent_clause_id=root.id,
            clause_number="4.1",
            page_number=10,
            clause_text="Verification of identity documents",
        ),
        db_path=temp_db,
    )
    grandchild = doc_repo.insert_clause(
        ClauseCreate(
            document_id=sample_document.id,
            parent_clause_id=child.id,
            clause_number="4.1(a)",
            page_number=11,
            clause_text="Officially Valid Documents for individuals",
        ),
        db_path=temp_db,
    )

    doc_clauses = doc_repo.get_clauses_by_document(sample_document.id, db_path=temp_db)
    assert [c.clause_number for c in doc_clauses] == ["4", "4.1", "4.1(a)"]
    assert [c.id for c in doc_repo.get_child_clauses(child.id, db_path=temp_db)] == [grandchild.id]


def test_obligations_linked_and_updated(temp_db: Path, sample_document, sample_obligation) -> None:
    """8. Obligations link to clauses, default to Pending citation, and allow updates."""
    assert sample_obligation.citation_status == CitationStatus.PENDING
    assert sample_obligation.applicability_status == ApplicabilityStatus.REQUIRES_REVIEW

    by_clause = obligation_repo.get_obligations_by_clause(
        sample_obligation.clause_id, db_path=temp_db
    )
    by_doc = obligation_repo.get_obligations_by_document(sample_document.id, db_path=temp_db)
    assert len(by_clause) == 1
    assert len(by_doc) == 1
    assert by_doc[0].source_quote != by_doc[0].requirement

    verified = obligation_repo.update_citation_verification(
        sample_obligation.id,
        CitationStatus.EXACT_MATCH,
        citation_match_score=0.98,
        db_path=temp_db,
    )
    assert verified.citation_status == CitationStatus.EXACT_MATCH
    assert verified.citation_match_score == pytest.approx(0.98)

    applicable = obligation_repo.update_applicability(
        sample_obligation.id,
        ApplicabilityStatus.APPLICABLE,
        applicable_entity="Commercial Banks",
        db_path=temp_db,
    )
    assert applicable.applicability_status == ApplicabilityStatus.APPLICABLE
    assert applicable.applicable_entity == "Commercial Banks"


def test_one_obligation_maps_to_multiple_policies_and_controls(
    temp_db: Path, sample_obligation
) -> None:
    """9. One obligation can map to both policies and controls stored in policies table."""
    policy = policy_repo.insert_policy(
        PolicyCreate(
            source="KYC Handbook v3.1",
            source_type=PolicySourceType.POLICY,
            section="Section 3.1",
            title="Customer Onboarding Policy",
            text="All new accounts require OVD verification prior to activation.",
            department="Compliance",
            owner_role="Chief Compliance Officer",
        ),
        db_path=temp_db,
    )
    control = policy_repo.insert_control(
        PolicyCreate(
            source="Enterprise Control Register",
            source_type=PolicySourceType.CONTROL,
            control_id="CTRL-KYC-004",
            title="Automated KYC Document Check",
            text="Core banking blocks account activation until KYC flag is verified.",
            department="IT Risk",
            owner_role="IT Controls Lead",
        ),
        db_path=temp_db,
    )

    assert len(policy_repo.get_policies(db_path=temp_db)) == 1
    assert len(policy_repo.get_controls(db_path=temp_db)) == 1

    m1 = finding_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=sample_obligation.id,
            policy_id=policy.id,
            similarity_score=0.89,
            coverage_status="Partial",
            evidence_quote="All new accounts require OVD verification.",
            mapping_reason="Addresses onboarding CDD requirement.",
        ),
        db_path=temp_db,
    )
    m2 = finding_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=sample_obligation.id,
            policy_id=control.id,
            similarity_score=0.82,
            coverage_status="Full",
            evidence_quote="Core banking blocks account activation until KYC flag is verified.",
            mapping_reason="Technical enforcement control for CDD.",
        ),
        db_path=temp_db,
    )

    mappings = finding_repo.get_mappings_by_obligation(sample_obligation.id, db_path=temp_db)
    assert {m.id for m in mappings} == {m1.id, m2.id}


def test_findings_evidence_and_actions_linkage(
    temp_db: Path, sample_obligation, sample_finding
) -> None:
    """10, 11, 12. Findings, evidence (with/without mapping), and actions link properly."""
    assert sample_finding.review_state == ReviewState.PENDING
    assert len(finding_repo.get_findings_by_review_state(ReviewState.PENDING, db_path=temp_db)) == 1
    assert len(finding_repo.get_findings_by_severity(SeverityLevel.HIGH, db_path=temp_db)) == 1

    # Evidence without policy mapping
    ev_reg = finding_repo.insert_finding_evidence(
        FindingEvidenceCreate(
            finding_id=sample_finding.id,
            mapping_id=None,
            evidence_type=EvidenceType.REGULATORY,
            evidence_text="Master Direction clause 4.1 mandates periodic CDD updates.",
            evidence_source="RBI/DBR/2015-16/18",
            relevance_score=0.95,
        ),
        db_path=temp_db,
    )
    assert ev_reg.mapping_id is None

    # Evidence with policy mapping
    policy = policy_repo.insert_policy(
        PolicyCreate(
            source="AML Policy",
            source_type=PolicySourceType.POLICY,
            text="Periodic KYC reviews occur annually for high-risk entities.",
        ),
        db_path=temp_db,
    )
    mapping = finding_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=sample_obligation.id,
            policy_id=policy.id,
            similarity_score=0.77,
        ),
        db_path=temp_db,
    )
    ev_pol = finding_repo.insert_finding_evidence(
        FindingEvidenceCreate(
            finding_id=sample_finding.id,
            mapping_id=mapping.id,
            evidence_type=EvidenceType.INTERNAL_POLICY,
            evidence_text="Periodic KYC reviews occur annually for high-risk entities.",
            evidence_source="AML Policy",
            relevance_score=0.77,
        ),
        db_path=temp_db,
    )

    evidence_list = finding_repo.get_evidence_by_finding(sample_finding.id, db_path=temp_db)
    assert {e.id for e in evidence_list} == {ev_reg.id, ev_pol.id}

    action = finding_repo.insert_action(
        ActionCreate(
            finding_id=sample_finding.id,
            action_description="Update onboarding policy to specify 2-year high-risk CDD refresh.",
            department="Compliance",
            owner_role="KYC Officer",
            suggested_due_date="2027-01-31",
            draft_amendment="Add Section 3.2.1 defining periodic review intervals.",
        ),
        db_path=temp_db,
    )
    assert action.action_status == ActionStatus.DRAFT
    assert action.suggested_due_date == "2027-01-31"
    assert action.approved_due_date is None

    actions = finding_repo.get_actions_by_finding(sample_finding.id, db_path=temp_db)
    assert [a.id for a in actions] == [action.id]


def test_review_events_append_only_and_protected(temp_db: Path, sample_finding) -> None:
    """13, 14, 15. Review events insert cleanly and block UPDATE/DELETE at DB and repo levels."""
    event = review_repo.record_review_event(
        ReviewEventCreate(
            finding_id=sample_finding.id,
            reviewer_id="officer_jane_doe",
            decision=ReviewDecision.EDIT,
            previous_state=ReviewState.PENDING,
            new_state=ReviewState.PENDING,
            old_value="severity=High",
            new_value="severity=Critical",
            comment="Escalated due to RBI supervisory focus.",
        ),
        db_path=temp_db,
    )

    history = review_repo.get_review_history_for_finding(sample_finding.id, db_path=temp_db)
    assert len(history) == 1
    assert history[0].id == event.id
    assert len(review_repo.get_all_review_events(db_path=temp_db)) == 1

    # Repository-level guards
    with pytest.raises(DatabaseError):
        review_repo.update_review_event(event.id, comment="Tampered")
    with pytest.raises(DatabaseError):
        review_repo.delete_review_event(event.id)

    # Direct SQLite trigger enforcement
    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(temp_db) as conn:
            conn.execute(
                "UPDATE review_events SET comment = 'Tampered' WHERE id = ?;",
                (event.id,),
            )

    with pytest.raises(DatabaseError, match="append-only"):
        with transaction(temp_db) as conn:
            conn.execute(
                "DELETE FROM review_events WHERE id = ?;",
                (event.id,),
            )


def test_duplicate_document_versions_rejected(temp_db: Path, sample_document) -> None:
    """16. Duplicate (document_id, version_number) entries are rejected."""
    doc_repo.register_document_version(
        DocumentVersionCreate(
            document_id=sample_document.id,
            version_number=1,
            file_path=sample_document.file_path,
            file_hash=sample_document.file_hash,
            change_description="Initial upload",
        ),
        db_path=temp_db,
    )
    with pytest.raises(DatabaseError):
        doc_repo.register_document_version(
            DocumentVersionCreate(
                document_id=sample_document.id,
                version_number=1,
                file_path="data/circulars/duplicate_v1.pdf",
                change_description="Duplicate version 1",
            ),
            db_path=temp_db,
        )


def test_duplicate_obligation_policy_mapping_rejected(
    temp_db: Path, sample_obligation
) -> None:
    """17. Duplicate (obligation_id, policy_id) mappings are rejected."""
    policy = policy_repo.insert_policy(
        PolicyCreate(
            source="Data Retention Policy",
            source_type=PolicySourceType.POLICY,
            text="Customer records retained for 5 years.",
        ),
        db_path=temp_db,
    )
    finding_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=sample_obligation.id,
            policy_id=policy.id,
            similarity_score=0.75,
        ),
        db_path=temp_db,
    )
    with pytest.raises(DatabaseError):
        finding_repo.insert_obligation_policy_mapping(
            ObligationPolicyMappingCreate(
                obligation_id=sample_obligation.id,
                policy_id=policy.id,
                similarity_score=0.80,
            ),
            db_path=temp_db,
        )


def test_invalid_enums_constraints_and_business_rules_rejected(
    temp_db: Path, sample_clause, sample_obligation
) -> None:
    """18. Invalid enum values and integrity constraints fail in Pydantic and SQLite."""
    # Pydantic rejects invalid enum / score / blank strings / pre-approved finding
    with pytest.raises(ValidationError):
        DocumentCreate(
            title="Bad Authority",
            authority="INVALID_AUTH",  # type: ignore[arg-type]
            file_name="x.pdf",
            file_path="data/circulars/x.pdf",
        )

    with pytest.raises(ValidationError):
        ObligationPolicyMappingCreate(
            obligation_id=sample_obligation.id,
            policy_id=generate_uuid(),
            similarity_score=1.5,
        )

    with pytest.raises(ValidationError):
        FindingCreate(
            obligation_id=sample_obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.CRITICAL,
            review_state=ReviewState.APPROVED,
        )

    with pytest.raises(ValidationError):
        ActionCreate(
            finding_id=generate_uuid(),
            action_description="Draft action",
            approved_due_date="2027-02-01",
        )

    # SQLite CHECK constraint rejects invalid status inserted via raw SQL
    with pytest.raises(DatabaseError):
        with transaction(temp_db) as conn:
            conn.execute(
                """
                INSERT INTO findings (
                    id, obligation_id, status, severity, review_state, created_at, updated_at
                ) VALUES (?, ?, 'InvalidStatus', 'High', 'Pending', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
                """,
                (generate_uuid(), sample_obligation.id),
            )

    # Verify organization and pipeline_run schemas + repositories work cleanly too
    org = doc_repo.insert_organization(
        OrganizationCreate(
            name="Acme National Bank",
            entity_type=EntityType.BANK,
            industry="Banking",
            regulatory_jurisdictions=["RBI", "DPDP Act 2023"],
        ),
        db_path=temp_db,
    )
    assert org.regulatory_jurisdictions == ["RBI", "DPDP Act 2023"]

    clause_doc_id = sample_clause.document_id
    run = doc_repo.insert_pipeline_run(
        PipelineRunCreate(
            document_id=clause_doc_id,
            stage="ingest",
            status=PipelineRunStatus.RUNNING,
        ),
        db_path=temp_db,
    )
    completed_run = doc_repo.update_pipeline_run_status(
        run.id,
        PipelineRunStatus.COMPLETED,
        records_processed=5,
        db_path=temp_db,
    )
    assert completed_run.status == PipelineRunStatus.COMPLETED
    assert completed_run.records_processed == 5


def test_transaction_rollback_and_connection_closure(temp_db: Path) -> None:
    """19 & 20. Failed transactions roll back atomically and connections close cleanly."""
    doc_id = generate_uuid()
    with pytest.raises(DatabaseError):
        with transaction(temp_db) as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, title, authority, file_name, file_path,
                    version_number, status, uploaded_at, updated_at
                ) VALUES (?, 'Rollback Test', 'RBI', 'rb.pdf', 'data/circulars/rb.pdf',
                    1, 'Uploaded', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
                """,
                (doc_id,),
            )
            # Trigger an integrity failure in the same transaction
            conn.execute(
                """
                INSERT INTO clauses (
                    id, document_id, page_number, clause_text, created_at
                ) VALUES (?, ?, 0, 'Invalid page number 0', '2026-01-01T00:00:00+00:00');
                """,
                (generate_uuid(), doc_id),
            )

    # First insert must have been rolled back
    assert doc_repo.get_document_by_id(doc_id, db_path=temp_db) is None

    # Connection returned by context manager must be closed on exit
    captured_conn: sqlite3.Connection | None = None
    with database_connection(temp_db) as conn:
        captured_conn = conn
        assert conn.execute("SELECT 1;").fetchone()[0] == 1

    assert captured_conn is not None
    with pytest.raises(sqlite3.ProgrammingError):
        captured_conn.execute("SELECT 1;")

    direct_conn = get_connection(temp_db)
    direct_conn.close()
    with pytest.raises(sqlite3.ProgrammingError):
        direct_conn.execute("SELECT 1;")


def test_concurrent_database_initialization_no_race_condition(tmp_path: Path) -> None:
    """Verify that multiple concurrent workers running initialize_database do not collide or fail."""
    import concurrent.futures

    concurrent_db = tmp_path / "concurrent" / "regulatory_compliance.db"
    num_workers = 6

    def worker_init():
        return initialize_database(db_path=concurrent_db)

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [executor.submit(worker_init) for _ in range(num_workers)]
        results = [f.result() for f in concurrent.futures.as_completed(futures)]

    assert len(results) == num_workers
    for res in results:
        assert res == concurrent_db.resolve()

    with database_connection(concurrent_db) as conn:
        applied = conn.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version ASC;"
        ).fetchall()
        assert len(applied) == 10
        # Check no duplicate versions
        versions = [row["version"] for row in applied]
        assert len(versions) == len(set(versions))

