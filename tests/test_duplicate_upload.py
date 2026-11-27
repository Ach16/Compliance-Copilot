"""Stage 3 tests for SHA-256 duplicate document detection and controlled retries."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core.ingest import IngestionStatus, ingest_regulatory_pdf
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.schemas import Authority


def _write_pdf(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 72), text)
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture()
def db_and_dir(tmp_path: Path) -> tuple[Path, Path]:
    db_path = tmp_path / "dup_test.db"
    circulars_dir = tmp_path / "circulars"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)
    return db_path, circulars_dir


def test_duplicate_sha256_returns_existing_without_duplicating_clauses(
    tmp_path: Path, db_and_dir: tuple[Path, Path]
) -> None:
    """Uploading an identical PDF returns DUPLICATE and creates no duplicate rows."""
    db_path, circulars_dir = db_and_dir
    pdf_one = _write_pdf(
        tmp_path / "circular_a.pdf",
        "4.1 Regulated Entities must appoint a Data Protection Officer.",
    )
    pdf_copy = _write_pdf(
        tmp_path / "circular_a_renamed.pdf",
        "4.1 Regulated Entities must appoint a Data Protection Officer.",
    )
    # Ensure exact same bytes for SHA-256 match
    pdf_copy.write_bytes(pdf_one.read_bytes())

    first = ingest_regulatory_pdf(
        pdf_one,
        title="DPDP Compliance Notice",
        authority=Authority.MEITY,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    second = ingest_regulatory_pdf(
        pdf_copy,
        title="Renamed Copy",
        authority=Authority.MEITY,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )

    assert first.ingestion_status == IngestionStatus.SUCCESS
    assert second.ingestion_status == IngestionStatus.DUPLICATE
    assert second.duplicate_detected is True
    assert second.document_id == first.document_id
    assert len(doc_repo.get_all_documents(db_path=db_path)) == 1
    assert len(doc_repo.get_document_versions(first.document_id, db_path=db_path)) == 1
    assert len(clause_repo.get_clauses_by_document(first.document_id, db_path=db_path)) == first.total_clauses


def test_identical_titles_with_different_hashes_are_not_duplicates(
    tmp_path: Path, db_and_dir: tuple[Path, Path]
) -> None:
    """Two distinct PDFs sharing the same title are ingested as separate documents."""
    db_path, circulars_dir = db_and_dir
    pdf_v1 = _write_pdf(tmp_path / "kyc_1.pdf", "4.1 Original circular directive text.")
    pdf_v2 = _write_pdf(tmp_path / "kyc_2.pdf", "4.1 Updated circular directive text with amendments.")

    res1 = ingest_regulatory_pdf(
        pdf_v1,
        title="Master Direction on KYC",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    res2 = ingest_regulatory_pdf(
        pdf_v2,
        title="Master Direction on KYC",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )

    assert res1.ingestion_status == IngestionStatus.SUCCESS
    assert res2.ingestion_status == IngestionStatus.SUCCESS
    assert res1.document_id != res2.document_id
    assert len(doc_repo.get_all_documents(db_path=db_path)) == 2
