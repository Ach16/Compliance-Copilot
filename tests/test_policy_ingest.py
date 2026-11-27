"""Tests for internal policy document and control register ingestion (Stage 6)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core.policy_ingest import (
    PolicyIngestionStatus,
    get_chunks_for_policy,
    ingest_control_entry,
    ingest_policy_document,
    list_policy_records,
)
from database.db import initialize_database
from database.schemas import PolicySourceType, PolicyStatus
from utils.exceptions import ValidationError


def _make_pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for page_text in pages:
        page = doc.new_page()
        page.insert_text((50, 72), page_text)
    doc.save(str(path))
    doc.close()
    return path


def test_ingest_valid_policy_pdf_and_extract_chunks(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    pdf = _make_pdf(
        tmp_path / "infosec_policy.pdf",
        [
            "1. Purpose & Governance\n"
            "Every business unit shall follow the Board-approved Information Security Policy.\n",
            "2. Annual Review\n"
            "The CISO must review and submit this policy for Board approval annually.\n",
        ],
    )

    result = ingest_policy_document(
        pdf,
        title="Information Security Policy",
        source_type=PolicySourceType.POLICY,
        policy_category="Information Security",
        effective_date="2026-01-01",
        department="Information Security",
        owner_role="CISO",
        db_path=db_path,
        policies_dir=policies_dir,
    )

    assert result.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert result.policy_id is not None
    assert result.version_number == 1
    assert result.total_chunks >= 2
    assert result.stored_file_path is not None
    assert Path(result.stored_file_path).exists()

    chunks = get_chunks_for_policy(result.policy_id, db_path=db_path)
    assert len(chunks) == result.total_chunks
    assert any(c.page_number == 1 for c in chunks)
    assert any(c.page_number == 2 for c in chunks)


def test_ingest_valid_txt_policy_document(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    txt_path = tmp_path / "access_standard.txt"
    txt_path.write_text(
        "Section 3.1 Multi-Factor Authentication\n"
        "All privileged administrative sessions shall enforce hardware MFA tokens.\n\n"
        "Section 3.2 Session Timeout\n"
        "Idle privileged sessions shall automatically lock after 10 minutes.\n",
        encoding="utf-8",
    )

    result = ingest_policy_document(
        txt_path,
        title="Access Control Standard",
        source_type=PolicySourceType.STANDARD,
        department="IT Security",
        db_path=db_path,
        policies_dir=policies_dir,
    )

    assert result.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert result.source_type == "STANDARD"
    assert result.total_chunks >= 1
    assert result.policy_id is not None
    chunks = get_chunks_for_policy(result.policy_id, db_path=db_path)
    assert any("Multi-Factor Authentication" in c.chunk_text for c in chunks)


def test_ingest_rejects_invalid_extension_empty_and_corrupted_pdf(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    bad_ext = tmp_path / "notes.docx"
    bad_ext.write_text("unsupported", encoding="utf-8")
    with pytest.raises(ValidationError, match="Unsupported"):
        ingest_policy_document(
            bad_ext,
            title="Bad Format",
            db_path=db_path,
            policies_dir=policies_dir,
        )

    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_text("", encoding="utf-8")
    with pytest.raises(ValidationError, match="empty"):
        ingest_policy_document(
            empty_txt,
            title="Empty Policy",
            db_path=db_path,
            policies_dir=policies_dir,
        )

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\nnot-actually-a-valid-pdf")
    failed = ingest_policy_document(
        corrupt_pdf,
        title="Corrupt Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert failed.ingestion_status == PolicyIngestionStatus.FAILED
    assert failed.error_message is not None


def test_ingest_duplicate_policy_hash_skipped_without_duplication(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    txt = tmp_path / "kyc_policy.txt"
    txt.write_text("1. KYC Verification\nCustomer identity shall be verified before onboarding.", encoding="utf-8")

    first = ingest_policy_document(
        txt,
        title="KYC Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    second = ingest_policy_document(
        txt,
        title="KYC Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )

    assert first.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert second.ingestion_status == PolicyIngestionStatus.DUPLICATE
    assert second.policy_id == first.policy_id
    assert len(list_policy_records(db_path=db_path)) == 1


def test_ingest_missing_title_or_empty_bytes_raises_validation_error(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    txt = tmp_path / "policy.txt"
    txt.write_text("1. Rule\nValid policy text.", encoding="utf-8")

    with pytest.raises(ValidationError, match="title"):
        ingest_policy_document(txt, title="   ", db_path=db_path, policies_dir=policies_dir)

    with pytest.raises(ValidationError, match="file_name"):
        ingest_policy_document(b"Policy bytes", title="Test", db_path=db_path, policies_dir=policies_dir)


def test_multiple_policy_versions_deactivate_previous_version(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    v1 = ingest_policy_document(
        b"1. Incident Reporting\nReport incidents within 24 hours.",
        file_name="incident_v1.txt",
        title="Incident Response Policy",
        source_type=PolicySourceType.POLICY,
        db_path=db_path,
        policies_dir=policies_dir,
    )
    v2 = ingest_policy_document(
        b"1. Incident Reporting\nReport incidents to CERT-In within 6 hours.",
        file_name="incident_v2.txt",
        title="Incident Response Policy",
        source_type=PolicySourceType.POLICY,
        db_path=db_path,
        policies_dir=policies_dir,
    )

    assert v1.version_number == 1
    assert v2.version_number == 2
    assert v1.policy_id in v2.superseded_policy_ids

    all_records = list_policy_records(active_only=False, db_path=db_path)
    active_records = list_policy_records(active_only=True, db_path=db_path)
    assert len(all_records) == 2
    assert len(active_records) == 1
    assert active_records[0].id == v2.policy_id


def test_ingest_control_register_entry_and_updates(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    initialize_database(db_path=db_path)

    c1 = ingest_control_entry(
        control_id="CTRL-IAM-01",
        title="Privileged Access MFA",
        description="Enforce phishing-resistant MFA on all production admin consoles.",
        control_objective="Prevent unauthorized privileged access",
        department="IT Security",
        owner_role="IAM Lead",
        control_frequency="Continuous",
        evidence_requirements="IdP MFA policy screenshot and monthly access logs",
        status=PolicyStatus.ACTIVE,
        db_path=db_path,
    )
    assert c1.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert c1.source_type == "Control"
    assert c1.total_chunks == 1
    assert c1.policy_id is not None

    chunks = get_chunks_for_policy(c1.policy_id, db_path=db_path)
    assert len(chunks) == 1
    assert "CTRL-IAM-01" in chunks[0].chunk_text
    assert chunks[0].section_number == "CTRL-IAM-01"

    with pytest.raises(ValidationError, match="control_id"):
        ingest_control_entry(
            control_id="   ",
            title="Invalid",
            description="Missing ID",
            db_path=db_path,
        )
