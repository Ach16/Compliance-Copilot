"""Stage 10 tests for evidence file extension, MIME, header, traversal, and size validation."""

from __future__ import annotations

import io
import zipfile

import pytest

from core.evidence_management import sanitize_evidence_filename, validate_evidence_bytes
from utils.exceptions import ValidationError


def _make_valid_zip_office_bytes(prefix_dir: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr(f"{prefix_dir}document.xml", "<doc>sample</doc>")
    return buf.getvalue()


def test_valid_pdf_png_docx_xlsx_txt_pass_validation() -> None:
    _, s1, m1, h1 = validate_evidence_bytes(
        b"%PDF-1.4\n%Sample compliance artifact", "control_report.pdf", mime_type="application/pdf"
    )
    assert (s1, m1) == (".pdf", "application/pdf") and len(h1) == 64

    _, s2, m2, _ = validate_evidence_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "screen.png", mime_type="image/png"
    )
    assert (s2, m2) == (".png", "image/png")

    docx_bytes = _make_valid_zip_office_bytes("word/")
    _, s3, _, _ = validate_evidence_bytes(docx_bytes, "updated_sop.docx")
    assert s3 == ".docx"

    xlsx_bytes = _make_valid_zip_office_bytes("xl/")
    _, s4, _, _ = validate_evidence_bytes(xlsx_bytes, "control_matrix.xlsx")
    assert s4 == ".xlsx"

    _, s5, _, _ = validate_evidence_bytes(b"log_id,status\n1,OK\n", "audit_export.csv")
    assert s5 == ".csv"


def test_unsafe_empty_corrupt_mismatched_and_traversal_files_rejected() -> None:
    with pytest.raises(ValidationError, match="empty"):
        validate_evidence_bytes(b"", "empty.pdf")

    with pytest.raises(ValidationError, match="exceeds maximum limit"):
        validate_evidence_bytes(b"%PDF-1.4" + b"A" * 2048, "big.pdf", max_bytes=100)

    for bad_name in ("../../etc/passwd.txt", "..\\secret.pdf", "C:\\Windows\\run.pdf"):
        with pytest.raises(ValidationError, match="traversal|directory path"):
            sanitize_evidence_filename(bad_name)

    for blocked in ("malware.exe", "script.ps1", "bundle.zip", "payload.sh"):
        with pytest.raises(ValidationError, match="Unsupported|not permitted"):
            sanitize_evidence_filename(blocked)

    # MIME mismatch
    with pytest.raises(ValidationError, match="MIME type"):
        validate_evidence_bytes(
            b"%PDF-1.4 hello", "fake.pdf", mime_type="image/png"
        )

    # Corrupt PDF header
    with pytest.raises(ValidationError, match="Invalid PDF signature"):
        validate_evidence_bytes(b"NOT_A_PDF_FILE", "broken.pdf")

    # Corrupt DOCX header / missing word/ content
    with pytest.raises(ValidationError, match="Invalid .DOCX"):
        validate_evidence_bytes(b"not_a_zip_at_all", "broken.docx")
    with pytest.raises(ValidationError, match="missing 'word/'"):
        validate_evidence_bytes(_make_valid_zip_office_bytes("xl/"), "wrong_office.docx")
