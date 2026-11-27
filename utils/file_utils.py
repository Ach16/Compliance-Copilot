"""Filesystem, PDF validation, hashing, and safe storage helpers."""

from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

from utils.exceptions import ValidationError

SUPPORTED_PDF_EXTENSIONS = {".pdf"}
PDF_MAGIC_HEADER = b"%PDF-"
DEFAULT_MAX_PDF_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB


def ensure_directory(path: Path) -> Path:
    """Create a directory and any missing parents, returning the resolved path."""
    resolved = path.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def sanitize_filename(filename: str) -> str:
    """Sanitize an uploaded filename to prevent path traversal and invalid characters."""
    if not filename or not filename.strip():
        raise ValidationError("Filename cannot be empty.")
    # Handle both Windows and POSIX separators before stripping to basename
    normalized = filename.replace("\\", "/")
    base_name = Path(normalized).name.strip()
    if not base_name or base_name in {".", ".."}:
        raise ValidationError("Filename cannot be empty or a directory traversal reference.")
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", base_name).strip("._")
    if not sanitized:
        return "document.pdf"
    if not sanitized.lower().endswith(".pdf"):
        return sanitized
    stem = sanitized[:-4].strip("._") or "document"
    return f"{stem}.pdf"


def validate_pdf_extension(filename_or_path: str | Path) -> None:
    """Verify the given filename or path has a `.pdf` extension."""
    suffix = Path(str(filename_or_path)).suffix.lower()
    if suffix not in SUPPORTED_PDF_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file extension '{suffix}'. Expected '.pdf'."
        )


def validate_pdf_size(size_bytes: int, max_bytes: int = DEFAULT_MAX_PDF_SIZE_BYTES) -> None:
    """Verify file size is non-empty and within the configured maximum limit."""
    if size_bytes <= 0:
        raise ValidationError("Uploaded PDF file is empty (0 bytes).")
    if size_bytes > max_bytes:
        max_mb = max_bytes / (1024 * 1024)
        actual_mb = size_bytes / (1024 * 1024)
        raise ValidationError(
            f"PDF file size ({actual_mb:.2f} MB) exceeds maximum allowed limit ({max_mb:.0f} MB)."
        )


def validate_pdf_signature(header_bytes: bytes) -> None:
    """Verify the file begins with a valid `%PDF-` signature header."""
    if not header_bytes or not header_bytes.lstrip().startswith(PDF_MAGIC_HEADER):
        raise ValidationError("Invalid PDF signature: file does not start with '%PDF-'.")


def validate_pdf_path(
    file_path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_PDF_SIZE_BYTES,
) -> Path:
    """Validate that a filesystem PDF exists, is within size limits, and has a PDF header."""
    resolved = file_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        raise ValidationError(f"PDF file does not exist: {resolved}")
    validate_pdf_extension(resolved)
    validate_pdf_size(resolved.stat().st_size, max_bytes=max_bytes)
    with resolved.open("rb") as fh:
        header = fh.read(1024)
    validate_pdf_signature(header)
    return resolved


def validate_pdf_bytes(
    data: bytes,
    filename: str,
    *,
    max_bytes: int = DEFAULT_MAX_PDF_SIZE_BYTES,
) -> str:
    """Validate in-memory PDF upload bytes and return a sanitized filename."""
    validate_pdf_extension(filename)
    validate_pdf_size(len(data), max_bytes=max_bytes)
    validate_pdf_signature(data[:1024])
    return sanitize_filename(filename)


def calculate_sha256_file(file_path: Path, chunk_size: int = 65536) -> str:
    """Calculate the SHA-256 hex digest of a file using streaming chunks."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def calculate_sha256_bytes(data: bytes) -> str:
    """Calculate the SHA-256 hex digest of an in-memory byte buffer."""
    return hashlib.sha256(data).hexdigest()


def build_unique_storage_path(
    target_dir: Path,
    sanitized_filename: str,
    *,
    file_hash: str | None = None,
) -> Path:
    """Build a collision-safe storage path inside `target_dir` without overwriting existing files."""
    resolved_dir = ensure_directory(target_dir)
    safe_name = sanitize_filename(sanitized_filename)
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"

    candidate = (resolved_dir / safe_name).resolve()
    if not candidate.is_relative_to(resolved_dir):
        raise ValidationError("Unsafe target storage path detected.")

    if not candidate.exists():
        return candidate

    stem = Path(safe_name).stem
    suffix = Path(safe_name).suffix
    if file_hash:
        hashed_candidate = (resolved_dir / f"{stem}_{file_hash[:8]}{suffix}").resolve()
        if not hashed_candidate.exists():
            return hashed_candidate

    counter = 1
    while True:
        numbered_candidate = (resolved_dir / f"{stem}_{counter}{suffix}").resolve()
        if not numbered_candidate.exists():
            return numbered_candidate
        counter += 1


def store_pdf_safely(
    source: Path | bytes,
    original_filename: str,
    target_dir: Path,
    *,
    file_hash: str | None = None,
) -> Path:
    """Persist a validated PDF into `target_dir` safely without overwriting existing files."""
    sanitized = sanitize_filename(original_filename)
    destination = build_unique_storage_path(target_dir, sanitized, file_hash=file_hash)

    if isinstance(source, bytes):
        destination.write_bytes(source)
    else:
        shutil.copy2(source, destination)
    return destination


def normalize_whitespace(text: str) -> str:
    """Collapse repeated whitespace into single spaces and trim surrounding whitespace."""
    return re.sub(r"\s+", " ", text).strip()
