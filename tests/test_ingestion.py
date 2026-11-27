"""Stage 3 tests for PDF file validation, ingestion orchestration, and DB persistence."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core.ingest import IngestionStatus, ingest_regulatory_pdf
from database.db import database_connection, initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.schemas import Authority, DocumentStatus
from utils.exceptions import DatabaseError, ValidationError
from utils.file_utils import (
    calculate_sha256_file,
    sanitize_filename,
    validate_pdf_bytes,
    validate_pdf_path,
)


def _create_synthetic_pdf(path: Path, pages_text: list[str], *, password: str | None = None) -> Path:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            page.insert_text((50, 72), text)
    if password:
        doc.save(
            str(path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=password,
            user_pw=password,
        )
    else:
        doc.save(str(path))
    doc.close()
    return path


@pytest.fixture()
def isolated_env(tmp_path: Path) -> tuple[Path, Path]:
    db_path = tmp_path / "db" / "test_ingest.db"
    circulars_dir = tmp_path / "circulars"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)
    return db_path, circulars_dir


def test_file_validation_rules(tmp_path: Path) -> None:
    """Validate extension, empty, oversized, corrupted signature, and unsafe filenames."""
    valid_pdf = _create_synthetic_pdf(
        tmp_path / "valid.pdf",
        ["1. Regulated entities shall maintain KYC records."],
    )
    assert validate_pdf_path(valid_pdf) == valid_pdf.resolve()

    # Invalid extension
    txt_file = tmp_path / "not_a_pdf.txt"
    txt_file.write_bytes(b"%PDF-1.4\nhello")
    with pytest.raises(ValidationError, match="extension"):
        validate_pdf_path(txt_file)

    # Empty file
    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")
    with pytest.raises(ValidationError, match="empty"):
        validate_pdf_path(empty_pdf)

    # Corrupted signature
    bad_sig = tmp_path / "fake.pdf"
    bad_sig.write_bytes(b"<html>not a pdf</html>")
    with pytest.raises(ValidationError, match="signature"):
        validate_pdf_path(bad_sig)

    # Oversized file
    with pytest.raises(ValidationError, match="exceeds maximum"):
        validate_pdf_bytes(b"%PDF-1.4" + b"0" * 2048, "big.pdf", max_bytes=1024)

    # Path traversal sanitized
    assert sanitize_filename("../../etc/passwd/circular 2026.pdf") == "circular_2026.pdf"
    with pytest.raises(ValidationError):
        sanitize_filename("..")


def test_end_to_end_pdf_ingestion_and_persistence(
    tmp_path: Path, isolated_env: tuple[Path, Path]
) -> None:
    """Valid PDF is stored safely, clauses linked in SQLite, and pipeline run recorded."""
    db_path, circulars_dir = isolated_env
    source_pdf = _create_synthetic_pdf(
        tmp_path / "rbi_kyc.pdf",
        [
            "4 Customer Due Diligence\n"
            "4.1 Regulated Entities shall verify identity prior to onboarding.\n"
            "(a) Obtain Officially Valid Documents.\n"
            "(i) Verify document authenticity."
        ],
    )

    result = ingest_regulatory_pdf(
        source_pdf,
        title="RBI Master Direction KYC",
        authority=Authority.RBI,
        reference_number="RBI/DBR/2015-16/18",
        publication_date="2016-02-25",
        db_path=db_path,
        circulars_dir=circulars_dir,
    )

    assert result.ingestion_status == IngestionStatus.SUCCESS
    assert result.document_id is not None
    assert result.file_hash == calculate_sha256_file(source_pdf)
    assert result.total_pages == 1
    assert result.total_clauses == 4
    assert result.numbered_clauses == 4
    assert result.duplicate_detected is False
    assert result.stored_file_path is not None
    assert Path(result.stored_file_path).is_file()

    doc = doc_repo.get_document_by_id(result.document_id, db_path=db_path)
    assert doc is not None
    assert doc.status == DocumentStatus.PROCESSED

    versions = doc_repo.get_document_versions(result.document_id, db_path=db_path)
    assert len(versions) == 1
    assert versions[0].version_number == 1

    saved_clauses = clause_repo.get_clauses_by_document(result.document_id, db_path=db_path)
    assert len(saved_clauses) == 4
    by_num = {c.clause_number: c for c in saved_clauses}
    assert by_num["4"].parent_clause_id is None
    assert by_num["4.1"].parent_clause_id == by_num["4"].id
    assert by_num["(a)"].parent_clause_id == by_num["4.1"].id
    assert by_num["(i)"].parent_clause_id == by_num["(a)"].id

    with database_connection(db_path) as conn:
        run_row = conn.execute(
            "SELECT * FROM pipeline_runs WHERE id = ?;", (result.pipeline_run_id,)
        ).fetchone()
    assert run_row is not None
    assert run_row["stage"] == "PDF_INGESTION"
    assert run_row["status"] == "Completed"
    assert run_row["records_processed"] == 4


def test_corrupted_and_encrypted_pdfs_fail_cleanly(
    tmp_path: Path, isolated_env: tuple[Path, Path]
) -> None:
    """Corrupted body or encrypted PDFs mark run Failed and preserve the PDF file."""
    db_path, circulars_dir = isolated_env

    corrupted = tmp_path / "corrupt_body.pdf"
    corrupted.write_bytes(b"%PDF-1.7\n%%corrupted-stream-bytes")
    res_corrupt = ingest_regulatory_pdf(
        corrupted,
        title="Corrupted Circular",
        authority=Authority.SEBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert res_corrupt.ingestion_status == IngestionStatus.FAILED
    assert res_corrupt.error_message is not None
    assert Path(res_corrupt.stored_file_path or "").is_file()

    encrypted = _create_synthetic_pdf(
        tmp_path / "locked.pdf",
        ["4.1 Confidential directive"],
        password="secret",
    )
    res_locked = ingest_regulatory_pdf(
        encrypted,
        title="Locked Circular",
        authority=Authority.IRDAI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert res_locked.ingestion_status == IngestionStatus.FAILED
    assert "password-protected" in (res_locked.error_message or "").lower()


def test_clause_persistence_failure_rolls_back_atomically(
    tmp_path: Path,
    isolated_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If clause insertion fails, no partial clauses remain and document is marked Failed."""
    db_path, circulars_dir = isolated_env
    source_pdf = _create_synthetic_pdf(
        tmp_path / "rollback_test.pdf",
        ["4 Governance\n4.1 Board oversight is mandatory."],
    )

    def _fail_bulk(*args, **kwargs):
        raise DatabaseError("Simulated DB failure during bulk clause insert.")

    monkeypatch.setattr(clause_repo, "insert_clauses_bulk", _fail_bulk)

    with pytest.raises(DatabaseError, match="Simulated DB failure"):
        ingest_regulatory_pdf(
            source_pdf,
            title="Rollback Circular",
            authority=Authority.MEITY,
            db_path=db_path,
            circulars_dir=circulars_dir,
        )

    docs = doc_repo.get_all_documents(db_path=db_path)
    assert len(docs) == 1
    assert docs[0].status == DocumentStatus.FAILED
    assert clause_repo.get_clauses_by_document(docs[0].id, db_path=db_path) == []
    assert Path(docs[0].file_path).is_file()
