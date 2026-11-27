"""Tests for Stage 6 SQLite repository persistence: policy_chunks & obligation_policy_mapping."""

from __future__ import annotations

from pathlib import Path

import pytest

from database.db import initialize_database
from utils.exceptions import DatabaseError
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    CoverageStatus,
    DocumentCreate,
    EvidenceVerificationStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PolicyChunkCreate,
    PolicyCreate,
    PolicySourceType,
)


def _seed_obligation_and_policies(db_path: Path) -> tuple[str, str, str, str, str, str]:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="IRDAI Circular",
            authority=Authority.IRDAI,
            file_name="irdai.pdf",
            file_path="data/circulars/irdai.pdf",
            file_hash="hash-repo-1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="5.1",
            clause_text="Maintain cyber security policy and incident control.",
            page_number=1,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Maintain cyber security policy and incident control.",
                    source_quote="Maintain cyber security policy and incident control.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            )
        ],
        db_path=db_path,
    )[0]

    p1 = policy_repo.insert_policy(
        PolicyCreate(
            source="Cyber Policy",
            title="Cyber Policy",
            source_type=PolicySourceType.POLICY,
            text="Section 1: Cyber security policy text.",
            version_number=1,
            is_active_version=True,
        ),
        db_path=db_path,
    )
    p2 = policy_repo.insert_policy(
        PolicyCreate(
            source="Control Register",
            control_id="CTRL-SOC-01",
            title="SOC Incident Control",
            source_type=PolicySourceType.CONTROL,
            text="Control description text.",
            version_number=1,
            is_active_version=True,
        ),
        db_path=db_path,
    )
    chunks1 = policy_repo.insert_policy_chunks_bulk(
        [
            PolicyChunkCreate(
                policy_id=p1.id,
                chunk_index=0,
                section_number="1",
                page_number=1,
                chunk_text="Section 1: Cyber security policy text.",
                chunk_hash="chash-1",
            )
        ],
        db_path=db_path,
    )
    chunks2 = policy_repo.insert_policy_chunks_bulk(
        [
            PolicyChunkCreate(
                policy_id=p2.id,
                chunk_index=0,
                section_number="CTRL-SOC-01",
                chunk_text="Control description text.",
                chunk_hash="chash-2",
            )
        ],
        db_path=db_path,
    )
    return doc.id, obl.id, p1.id, p2.id, chunks1[0].id, chunks2[0].id


def test_many_to_many_mappings_version_history_and_document_filtering(tmp_path: Path) -> None:
    db_path = tmp_path / "repo.db"
    initialize_database(db_path=db_path)
    doc_id, obl_id, p1_id, p2_id, c1_id, c2_id = _seed_obligation_and_policies(db_path)

    m1 = policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl_id,
            policy_id=p1_id,
            chunk_id=c1_id,
            policy_version=1,
            section_reference="1",
            source_page_number=1,
            similarity_score=0.92,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="Section 1: Cyber security policy text.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
            mapping_reason="Covers policy governance.",
            covered_components=["Cyber policy"],
            uncovered_components=["SOC incident SLA"],
            requires_review=False,
            mapping_version="v1",
            is_current=True,
        ),
        db_path=db_path,
    )
    m2 = policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl_id,
            policy_id=p2_id,
            chunk_id=c2_id,
            policy_version=1,
            section_reference="CTRL-SOC-01",
            similarity_score=0.87,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="Control description text.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
            mapping_reason="Covers SOC monitoring control.",
            covered_components=["Incident control"],
            uncovered_components=[],
            requires_review=False,
            mapping_version="v1",
            is_current=True,
        ),
        db_path=db_path,
    )

    assert m1.covered_components == ["Cyber policy"]
    assert m2.uncovered_components == []
    assert len(policy_repo.get_mappings_by_document(doc_id, current_only=True, db_path=db_path)) == 2

    # Mark v1 historical and insert v2 mapping
    updated = policy_repo.mark_mappings_historical(obl_id, db_path=db_path)
    assert updated == 2
    assert policy_repo.get_mappings_by_obligation(obl_id, current_only=True, db_path=db_path) == []
    assert len(policy_repo.get_mappings_by_obligation(obl_id, current_only=False, db_path=db_path)) == 2


def test_unique_constraint_and_foreign_key_enforcement(tmp_path: Path) -> None:
    db_path = tmp_path / "constraints.db"
    initialize_database(db_path=db_path)
    _, obl_id, p1_id, _, c1_id, _ = _seed_obligation_and_policies(db_path)

    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl_id,
            policy_id=p1_id,
            chunk_id=c1_id,
            coverage_status=CoverageStatus.FULL_COVERAGE,
            mapping_version="stage6_v1",
        ),
        db_path=db_path,
    )

    # Same (obligation_id, policy_id, mapping_version) violates UNIQUE index
    with pytest.raises(DatabaseError):
        policy_repo.insert_obligation_policy_mapping(
            ObligationPolicyMappingCreate(
                obligation_id=obl_id,
                policy_id=p1_id,
                chunk_id=c1_id,
                coverage_status=CoverageStatus.FULL_COVERAGE,
                mapping_version="stage6_v1",
            ),
            db_path=db_path,
        )

    # Nonexistent obligation_id violates foreign key constraint
    with pytest.raises(DatabaseError):
        policy_repo.insert_obligation_policy_mapping(
            ObligationPolicyMappingCreate(
                obligation_id="00000000-0000-4000-8000-000000009999",
                policy_id=p1_id,
                chunk_id=c1_id,
                coverage_status=CoverageStatus.UNCLEAR,
                mapping_version="stage6_v1",
            ),
            db_path=db_path,
        )
