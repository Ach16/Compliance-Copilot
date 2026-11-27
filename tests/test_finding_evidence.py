"""Tests for Stage 7 multi-source finding_evidence persistence and traceability."""

from __future__ import annotations

from pathlib import Path

import pytest

from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    EvidenceType,
    FindingCreate,
    FindingEvidenceCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PolicyCreate,
    PolicySourceType,
    SeverityLevel,
    generate_uuid,
)
from utils.exceptions import DatabaseError


def test_finding_evidence_multi_source_traceability_and_fk_enforcement(tmp_path: Path) -> None:
    db_path = tmp_path / "evidence.db"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="IRDAI Cyber Security Guidelines",
            authority=Authority.IRDAI,
            file_name="irdai.pdf",
            file_path="data/circulars/irdai.pdf",
            file_hash="hash-ev-1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="6.2",
            clause_text="Insurers shall retain security logs for at least 180 days.",
            page_number=7,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Retain security logs for 180 days.",
                    source_quote="Insurers shall retain security logs for at least 180 days.",
                    source_page_number=7,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                7,
            )
        ],
        db_path=db_path,
    )[0]

    pol = policy_repo.insert_policy(
        PolicyCreate(
            source="Logging Standard",
            title="Enterprise Logging Standard",
            source_type=PolicySourceType.STANDARD,
            text="Audit logs are retained for 90 days in SIEM.",
        ),
        db_path=db_path,
    )
    mapping = policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl.id,
            policy_id=pol.id,
            similarity_score=0.88,
            evidence_quote="Audit logs are retained for 90 days in SIEM.",
            mapping_reason="Retention period is 90 days vs required 180 days.",
        ),
        db_path=db_path,
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=45,
        ),
        db_path=db_path,
    )

    items = finding_repo.insert_finding_evidence_bulk(
        [
            FindingEvidenceCreate(
                finding_id=finding.id,
                mapping_id=None,
                evidence_type=EvidenceType.REGULATORY_SOURCE,
                source_id=obl.id,
                source_reference="IRDAI Cyber Security Guidelines | Clause 6.2",
                evidence_text=obl.source_quote,
                evidence_source=doc.title,
                verification_status="EXACT_MATCH",
                page_number=7,
                relevance_score=1.0,
            ),
            FindingEvidenceCreate(
                finding_id=finding.id,
                mapping_id=mapping.id,
                evidence_type=EvidenceType.INTERNAL_POLICY_RECORD,
                source_id=pol.id,
                source_reference="Enterprise Logging Standard v1",
                evidence_text="Audit logs are retained for 90 days in SIEM.",
                evidence_source="Enterprise Logging Standard",
                verification_status="EXACT_MATCH",
                page_number=2,
                relevance_score=0.88,
            ),
            FindingEvidenceCreate(
                finding_id=finding.id,
                mapping_id=mapping.id,
                evidence_type=EvidenceType.MAPPING_ANALYSIS,
                source_id=mapping.id,
                source_reference="Stage 6 Mapping",
                evidence_text=mapping.mapping_reason or "",
                evidence_source="Stage 6 Mapping",
                relevance_score=0.88,
            ),
        ],
        db_path=db_path,
    )

    assert len(items) == 3
    by_type = {i.evidence_type: i for i in items}
    assert by_type[EvidenceType.REGULATORY_SOURCE].page_number == 7
    assert by_type[EvidenceType.INTERNAL_POLICY_RECORD].mapping_id == mapping.id
    assert by_type[EvidenceType.MAPPING_ANALYSIS].source_id == mapping.id

    with pytest.raises(DatabaseError):
        finding_repo.insert_finding_evidence(
            FindingEvidenceCreate(
                finding_id=generate_uuid(),
                evidence_type=EvidenceType.REGULATORY_CLAUSE,
                evidence_text="Orphan evidence must fail FK check.",
            ),
            db_path=db_path,
        )
