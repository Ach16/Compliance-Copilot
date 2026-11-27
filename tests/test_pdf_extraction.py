"""Stage 3 tests for PyMuPDF page-by-page extraction and text normalization."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core.extract import extract_pdf_pages
from utils.exceptions import DocumentProcessingError
from utils.text_utils import (
    detect_repeated_headers_footers,
    normalize_clause_text,
    normalize_page_text,
)


def _write_pdf(path: Path, pages: list[str], *, password: str | None = None) -> Path:
    doc = pymupdf.open()
    for content in pages:
        page = doc.new_page()
        if content:
            page.insert_text((50, 72), content)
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


def test_multi_page_extraction_preserves_raw_text_and_empty_pages(tmp_path: Path) -> None:
    """Pages extract 1-based with preserved raw text and warnings on empty pages."""
    pdf_path = _write_pdf(
        tmp_path / "multipage.pdf",
        [
            "Page one regulatory text with sufficient characters for extraction.",
            "",
            "Page three continues with additional obligations and regulatory references.",
        ],
    )
    result = extract_pdf_pages(pdf_path, min_chars_per_page=20)

    assert result.total_pages == 3
    assert result.pages_with_text == 2
    assert result.ocr_required is False
    assert [p.page_number for p in result.pages] == [1, 2, 3]
    assert "Page one regulatory text" in result.pages[0].raw_text
    assert result.pages[1].character_count == 0
    assert any("Page 2" in w for w in result.pages[1].warnings)


def test_scanned_pdf_detected_as_ocr_required(tmp_path: Path) -> None:
    """PDFs with empty or image-only pages are flagged OCR_REQUIRED."""
    scanned_pdf = _write_pdf(tmp_path / "scanned.pdf", ["", "", ""])
    result = extract_pdf_pages(scanned_pdf, min_chars_per_page=30)

    assert result.total_pages == 3
    assert result.total_characters == 0
    assert result.ocr_required is True
    assert any("OCR_REQUIRED" in w for w in result.warnings)


def test_corrupted_and_encrypted_pdf_raise_clear_errors(tmp_path: Path) -> None:
    """Corrupted or password-protected PDFs raise DocumentProcessingError."""
    corrupt_path = tmp_path / "broken.pdf"
    corrupt_path.write_bytes(b"%PDF-1.5\nbroken content")
    with pytest.raises(DocumentProcessingError, match="Corrupted or unreadable"):
        extract_pdf_pages(corrupt_path)

    encrypted_path = _write_pdf(
        tmp_path / "encrypted.pdf",
        ["Secret compliance directive"],
        password="pass",
    )
    with pytest.raises(DocumentProcessingError, match="password-protected"):
        extract_pdf_pages(encrypted_path)


def test_text_normalization_preserves_clauses_dates_and_raw_text() -> None:
    """Normalization cleans whitespace/hyphens while preserving clause numbers and dates."""
    raw = (
        "Reserve Bank Header\r\n"
        "4.1   Regulated   entities  shall  comply  by  31.03.2026\r\n"
        "with  regu-\nlatory  reporting;  including  Section 12(1).\r\n"
        "Page 1 of 4"
    )
    pages = [
        "Reserve Bank Header\nBody A\nPage 1 of 4",
        "Reserve Bank Header\nBody B\nPage 2 of 4",
        "Reserve Bank Header\nBody C\nPage 3 of 4",
    ]
    repeated = detect_repeated_headers_footers(pages)
    assert "Reserve Bank Header" in repeated

    normalized = normalize_page_text(raw, repeated_headers_footers=repeated)
    assert "Reserve Bank Header" not in normalized
    assert "4.1 Regulated entities shall comply by 31.03.2026" in normalized
    assert "regulatory reporting; including Section 12(1)." in normalized
    # Raw text must remain untouched
    assert "regu-\nlatory" in raw
    assert normalize_clause_text("4.1   A  regu-\nlation,  dated 25.02.2016.") == (
        "4.1 A regulation, dated 25.02.2016."
    )
