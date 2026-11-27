"""Stage 10 tests for safe evidence file storage, cleanup on DB error, duplicate SHA256, and integrity reads."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.evidence_management import (
    link_existing_evidence_to_action,
    read_evidence_bytes,
    submit_evidence_file,
)
from core.review_workflow import submit_action_decision
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.schemas import (
    ActionCreate,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationType,
    RemediationEvidenceType,
    ReviewDecision,
    ReviewerIdentity,
    SeverityLevel,
)
from utils.exceptions import DatabaseError, DuplicateEvidenceError, ValidationError


def _seed_two_approved_actions(tmp_path: Path):
    db_path = tmp_path / "ev_storage.db"
    storage_dir = tmp_path / "remediation_evidence"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Storage & Control Circular",
            authority=Authority.RBI,
            file_name="rbi_stor.pdf",
            file_path="data/circulars/rbi_stor.pdf",
            file_hash="hash_ev_stor_1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="9.1",
            page_number=4,
            clause_text="Encrypt customer backups at rest.",
        ),
        db_path=db_path,
    )
    obligation = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    requirement="Encrypt customer backups at rest.",
                    obligation_type=ObligationType.MANDATORY,
                    applicability_status=ApplicabilityStatus.APPLICABLE,
                    source_quote="Encrypt customer backups at rest.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                4,
            )
        ],
        db_path=db_path,
    )[0]
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=FindingStatus.NON_COMPLIANT,
            severity=SeverityLevel.HIGH,
            severity_score=44,
            review_priority=2,
            analysis_summary="Unencrypted backup policy.",
        ),
        db_path=db_path,
    )
    a1 = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Enable KMS encryption on primary backups.",
            verification_criteria="KMS config screenshot.",
        ),
        db_path=db_path,
    )
    a2 = action_repo.insert_action(
        ActionCreate(
            finding_id=finding.id,
            action_description="Enable KMS encryption on replica backups.",
            verification_criteria="KMS config screenshot.",
        ),
        db_path=db_path,
    )
    reviewer = ReviewerIdentity(
        reviewer_id="officer_1",
        display_name="Officer 1",
        role="COMPLIANCE_REVIEWER",
        is_demo_identity=True,
    )
    for act in (a1, a2):
        submit_action_decision(
            action_id=act.id,
            decision=ReviewDecision.APPROVE,
            reviewer=reviewer,
            comment="Approved.",
            db_path=db_path,
        )
    return db_path, storage_dir, a1, a2, reviewer


def test_duplicate_hash_detection_multi_action_link_and_tamper_protection(tmp_path: Path) -> None:
    db_path, storage_dir, a1, a2, reviewer = _seed_two_approved_actions(tmp_path)
    payload = b"%PDF-1.4 KMS encryption policy attestation"

    ev1 = submit_evidence_file(
        action_id=a1.id,
        evidence_type=RemediationEvidenceType.CONTROL_CONFIGURATION,
        title="KMS Backup Encryption Config",
        description="Configuration covering primary & replica S3 buckets.",
        original_filename="kms config report!!.pdf",
        file_bytes=payload,
        submitted_by="cloud_engineer",
        storage_dir=storage_dir,
        db_path=db_path,
    )
    stored_path = Path(ev1.file_path)
    assert stored_path.is_file()
    assert stored_path.parent.resolve() == storage_dir.resolve()

    # Duplicate upload raises DuplicateEvidenceError without duplicating files/rows
    with pytest.raises(DuplicateEvidenceError) as exc_info:
        submit_evidence_file(
            action_id=a2.id,
            evidence_type=RemediationEvidenceType.CONTROL_CONFIGURATION,
            title="Duplicate upload",
            description="Same file uploaded again.",
            original_filename="duplicate.pdf",
            file_bytes=payload,
            submitted_by="cloud_engineer",
            storage_dir=storage_dir,
            db_path=db_path,
        )
    assert exc_info.value.existing_evidence.id == ev1.id
    assert len(list(storage_dir.iterdir())) == 1

    # Explicit multi-action linking succeeds
    link = link_existing_evidence_to_action(
        evidence_id=ev1.id,
        target_action_id=a2.id,
        relationship_description="Covers replica encryption verification as well.",
        reviewer=reviewer,
        db_path=db_path,
    )
    assert link.action_id == a2.id
    assert [e.id for e in rem_evidence_repo.get_evidence_for_action(a2.id, db_path=db_path)] == [ev1.id]

    # Controlled read validates SHA256
    loaded_rec, loaded_bytes = read_evidence_bytes(
        evidence_id=ev1.id,
        action_id=a2.id,
        reviewer=reviewer,
        storage_dir=storage_dir,
        db_path=db_path,
    )
    assert loaded_rec.id == ev1.id and loaded_bytes == payload

    # File tampering on disk triggers SHA256 integrity error
    stored_path.write_bytes(b"%PDF-1.4 TAMPERED")
    with pytest.raises(ValidationError, match="SHA-256 mismatch"):
        read_evidence_bytes(
            evidence_id=ev1.id,
            action_id=a1.id,
            reviewer=reviewer,
            storage_dir=storage_dir,
            db_path=db_path,
        )


def test_file_cleaned_up_when_db_persistence_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, storage_dir, a1, _, _ = _seed_two_approved_actions(tmp_path)

    def _boom(*args, **kwargs):
        raise DatabaseError("Simulated DB failure on evidence insert")

    monkeypatch.setattr(rem_evidence_repo, "insert_evidence_with_event", _boom)

    with pytest.raises(DatabaseError, match="Simulated DB failure"):
        submit_evidence_file(
            action_id=a1.id,
            evidence_type=RemediationEvidenceType.SYSTEM_LOG,
            title="Cleanup Check Log",
            description="Must be cleaned up on failure.",
            original_filename="audit.txt",
            file_bytes=b"sample log entry",
            submitted_by="eng_user",
            storage_dir=storage_dir,
            db_path=db_path,
        )

    assert not storage_dir.exists() or list(storage_dir.iterdir()) == []
    assert rem_evidence_repo.get_all_evidence(db_path=db_path) == []
