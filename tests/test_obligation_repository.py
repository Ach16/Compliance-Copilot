"""Stage 5 repository tests for obligations persistence, filtering, idempotency, and FK integrity."""

from __future__ import annotations

from pathlib import Path

import pytest

from database.db import initialize_database, transaction
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    DeadlineType,
    DocumentCreate,
    ObligationCreate,
    ObligationType,
    generate_uuid,
)
from utils.exceptions import DatabaseError


@pytest.fixture()
def repo_env(tmp_path: Path) -> tuple[Path, str, str]:
    db_path = tmp_path / "repo_obligations.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="SEBI Cybersecurity Circular",
            authority=Authority.SEBI,
            file_name="sebi_cyber.pdf",
            file_path="data/circulars/sebi_cyber.pdf",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="3.1",
            page_number=2,
            clause_text="Intermediaries shall conduct VAPT twice a year.",
        ),
        db_path=db_path,
    )
    return db_path, doc.id, clause.id


def test_insert_retrieve_filter_and_paginate_obligations(
    repo_env: tuple[Path, str, str]
) -> None:
    """Obligations insert, filter by status/type/ambiguity/deadline, and paginate accurately."""
    db_path, doc_id, clause_id = repo_env

    o1 = ObligationCreate(
        clause_id=clause_id,
        requirement="Conduct VAPT twice annually.",
        obligation_type=ObligationType.MANDATORY,
        regulatory_action="Perform VAPT assessment",
        deadline_text="twice a year",
        deadline_type=DeadlineType.RECURRING,
        source_quote="Intermediaries shall conduct VAPT twice a year.",
        idempotency_key="idem_key_1",
    )
    o2 = ObligationCreate(
        clause_id=clause_id,
        requirement="Notify CERT-In within 6 hours of incident.",
        obligation_type=ObligationType.REPORTING,
        regulatory_action="Report incident",
        deadline_text="within 6 hours",
        deadline_type=DeadlineType.RELATIVE,
        source_quote="Incidents must be reported within 6 hours.",
        ambiguity_flag=True,
        ambiguity_reason="Threshold definition cross-referenced.",
        idempotency_key="idem_key_2",
    )

    saved = obligation_repo.insert_obligations_with_verification(
        [
            (o1, CitationStatus.EXACT_MATCH, 1.0, 2),
            (o2, CitationStatus.PROBABLE_MATCH, 0.94, 2),
        ],
        db_path=db_path,
    )
    assert len(saved) == 2

    assert len(obligation_repo.get_obligations_by_clause(clause_id, db_path=db_path)) == 2
    assert len(obligation_repo.get_obligations_by_document(doc_id, db_path=db_path)) == 2
    assert (
        len(
            obligation_repo.get_obligations_by_citation_status(
                CitationStatus.EXACT_MATCH, db_path=db_path
            )
        )
        == 1
    )
    assert (
        len(obligation_repo.get_obligations_by_type(ObligationType.REPORTING, db_path=db_path))
        == 1
    )
    assert (
        len(
            obligation_repo.get_obligations_by_document(
                doc_id, ambiguity_only=True, db_path=db_path
            )
        )
        == 1
    )
    assert (
        len(
            obligation_repo.get_obligations_by_document(
                doc_id, deadline_type=DeadlineType.RECURRING, db_path=db_path
            )
        )
        == 1
    )
    assert len(obligation_repo.get_obligations_by_document(doc_id, limit=1, offset=1, db_path=db_path)) == 1
    found = obligation_repo.find_obligation_by_idempotency_key("idem_key_1", db_path=db_path)
    assert found is not None
    assert found.id == o1.id


def test_duplicate_idempotency_key_fk_enforcement_and_rollback(
    repo_env: tuple[Path, str, str]
) -> None:
    """Duplicate idempotency_key, invalid clause_id FK, and failed transactions reject cleanly."""
    db_path, doc_id, clause_id = repo_env

    obligation_repo.insert_obligation(
        ObligationCreate(
            clause_id=clause_id,
            requirement="Req 1",
            obligation_type=ObligationType.MANDATORY,
            source_quote="Quote 1",
            idempotency_key="dup_key",
        ),
        db_path=db_path,
    )

    with pytest.raises(DatabaseError):
        obligation_repo.insert_obligation(
            ObligationCreate(
                clause_id=clause_id,
                requirement="Req 1 repeat",
                obligation_type=ObligationType.MANDATORY,
                source_quote="Quote 1",
                idempotency_key="dup_key",
            ),
            db_path=db_path,
        )

    # Foreign key rejection
    with pytest.raises(DatabaseError):
        obligation_repo.insert_obligation(
            ObligationCreate(
                clause_id=generate_uuid(),
                requirement="Orphan",
                obligation_type=ObligationType.ADVISORY,
                source_quote="Orphan quote",
            ),
            db_path=db_path,
        )

    # Rollback atomicity
    bad_id = generate_uuid()
    with pytest.raises(DatabaseError):
        with transaction(db_path) as conn:
            conn.execute(
                """
                INSERT INTO obligations (
                    id, clause_id, requirement, obligation_type, source_quote,
                    citation_status, created_at, updated_at
                ) VALUES (?, ?, 'Rollback Req', 'Mandatory', 'Rollback Quote',
                    'Pending', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
                """,
                (bad_id, clause_id),
            )
            conn.execute(
                """
                INSERT INTO obligations (
                    id, clause_id, requirement, obligation_type, source_quote,
                    citation_status, created_at, updated_at
                ) VALUES (?, ?, 'Invalid Type', 'BadType', 'Quote',
                    'Pending', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
                """,
                (generate_uuid(), clause_id),
            )

    assert obligation_repo.get_obligation_by_id(bad_id, db_path=db_path) is None
    assert len(obligation_repo.get_obligations_by_document(doc_id, db_path=db_path)) == 1
