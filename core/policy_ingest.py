"""Internal policy and control register ingestion, versioning, and chunk persistence (Stage 6)."""

from __future__ import annotations

import shutil
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field

from config.settings import get_settings
from core.extract import extract_pdf_pages
from core.policy_chunker import chunk_policy_text
from database.db import initialize_database
from database.repositories import policies as policy_repo
from database.schemas import (
    PolicyChunkCreate,
    PolicyChunkRecord,
    PolicyCreate,
    PolicyRecord,
    PolicySourceType,
    PolicyStatus,
)
from utils.exceptions import DocumentProcessingError, ValidationError
from utils.file_utils import (
    build_unique_storage_path,
    calculate_sha256_bytes,
    calculate_sha256_file,
    sanitize_filename,
    validate_pdf_bytes,
    validate_pdf_path,
)
from utils.logger import get_logger

logger = get_logger("core.policy_ingest")

SUPPORTED_POLICY_EXTENSIONS = {".pdf", ".txt", ".csv", ".json", ".md"}


class PolicyIngestionStatus(str, Enum):
    SUCCESS = "SUCCESS"
    DUPLICATE = "DUPLICATE"
    FAILED = "FAILED"


class PolicyIngestionResult(BaseModel):
    """Structured result of policy or control register ingestion."""

    policy_id: str | None = None
    policy_title: str
    source_type: PolicySourceType
    version_number: int = 1
    file_hash: str | None = None
    ingestion_status: PolicyIngestionStatus
    total_chunks: int = 0
    superseded_policy_ids: list[str] = Field(default_factory=list)
    stored_file_path: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error_message: str | None = None


def _sanitize_policy_filename(filename: str) -> str:
    base = Path(filename.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        raise ValidationError("Policy filename cannot be empty or a traversal reference.")
    suffix = Path(base).suffix.lower()
    if suffix not in SUPPORTED_POLICY_EXTENSIONS:
        raise ValidationError(
            f"Unsupported policy file extension '{suffix}'. Supported: {sorted(SUPPORTED_POLICY_EXTENSIONS)}."
        )
    if suffix == ".pdf":
        return sanitize_filename(base)
    stem = sanitize_filename(Path(base).stem).removesuffix(".pdf")
    return f"{stem}{suffix}"


def _store_policy_file_safely(
    source: Path | bytes,
    safe_name: str,
    target_dir: Path,
    *,
    file_hash: str,
) -> Path:
    suffix = Path(safe_name).suffix.lower()
    if suffix == ".pdf":
        dest = build_unique_storage_path(target_dir, safe_name, file_hash=file_hash)
    else:
        resolved_dir = target_dir.resolve()
        resolved_dir.mkdir(parents=True, exist_ok=True)
        dest = (resolved_dir / safe_name).resolve()
        if not dest.is_relative_to(resolved_dir):
            raise ValidationError("Unsafe target policy path detected.")
        if dest.exists():
            dest = (resolved_dir / f"{Path(safe_name).stem}_{file_hash[:8]}{suffix}").resolve()
    if isinstance(source, bytes):
        dest.write_bytes(source)
    else:
        shutil.copy2(source, dest)
    return dest


def _extract_txt_text(file_path: Path) -> str:
    raw = file_path.read_bytes()
    if not raw or not raw.strip():
        raise DocumentProcessingError("Uploaded TXT policy file is empty.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def ingest_policy_document(
    source: Path | bytes,
    *,
    title: str,
    source_type: PolicySourceType | str = PolicySourceType.POLICY,
    file_name: str | None = None,
    policy_category: str | None = None,
    effective_date: str | None = None,
    last_reviewed_date: str | None = None,
    department: str | None = None,
    owner_role: str | None = None,
    status: PolicyStatus = PolicyStatus.ACTIVE,
    db_path: Path | None = None,
    policies_dir: Path | None = None,
    max_upload_size_mb: int | None = None,
) -> PolicyIngestionResult:
    """Validate, version, extract, chunk, and persist an internal policy PDF or TXT file."""
    if not title or not title.strip():
        raise ValidationError("Policy title must not be empty.")
    clean_title = title.strip()
    validated_type = PolicySourceType(source_type)

    settings = get_settings()
    initialize_database(db_path=db_path)
    max_bytes = (
        (max_upload_size_mb if max_upload_size_mb is not None else settings.max_upload_size_mb)
        * 1024
        * 1024
    )
    target_dir = policies_dir or settings.policies_directory

    if isinstance(source, bytes):
        if not file_name:
            raise ValidationError("file_name is required when ingesting policy bytes.")
        safe_name = _sanitize_policy_filename(file_name)
        if len(source) == 0:
            raise ValidationError("Uploaded policy file is empty (0 bytes).")
        if len(source) > max_bytes:
            raise ValidationError("Policy file exceeds maximum upload size limit.")
        if safe_name.endswith(".pdf"):
            validate_pdf_bytes(source, safe_name, max_bytes=max_bytes)
        file_hash = calculate_sha256_bytes(source)
    else:
        src_path = Path(source).resolve()
        if not src_path.is_file():
            raise ValidationError(f"Policy file does not exist: {src_path}")
        safe_name = _sanitize_policy_filename(file_name or src_path.name)
        file_size = src_path.stat().st_size
        if file_size == 0:
            raise ValidationError("Policy file is empty (0 bytes).")
        if file_size > max_bytes:
            raise ValidationError("Policy file exceeds maximum upload size limit.")
        if safe_name.endswith(".pdf"):
            validate_pdf_path(src_path, max_bytes=max_bytes)
        file_hash = calculate_sha256_file(src_path)

    # Duplicate check by SHA-256 hash
    existing = policy_repo.find_policy_by_hash(file_hash, db_path=db_path)
    if existing is not None:
        existing_chunks = policy_repo.get_policy_chunks_by_policy(existing.id, db_path=db_path)
        logger.info("Duplicate policy upload detected (hash=%s, id=%s).", file_hash[:12], existing.id)
        return PolicyIngestionResult(
            policy_id=existing.id,
            policy_title=existing.title or existing.source,
            source_type=existing.source_type,
            version_number=existing.version_number,
            file_hash=file_hash,
            ingestion_status=PolicyIngestionStatus.DUPLICATE,
            total_chunks=len(existing_chunks),
            stored_file_path=existing.file_path,
            warnings=[f"Policy file already ingested (policy_id={existing.id})."],
        )

    stored_path = _store_policy_file_safely(
        source, safe_name, target_dir, file_hash=file_hash
    )

    try:
        pages_for_chunking: list[tuple[int | None, str]] = []
        warnings: list[str] = []

        if safe_name.endswith(".pdf"):
            extraction = extract_pdf_pages(stored_path)
            if extraction.ocr_required or extraction.total_characters == 0:
                raise DocumentProcessingError(
                    "Policy PDF contains no extractable text or requires OCR."
                )
            pages_for_chunking = [
                (p.page_number, p.normalized_text or p.raw_text)
                for p in extraction.pages
                if (p.normalized_text or p.raw_text).strip()
            ]
            warnings.extend(extraction.warnings)
            full_text = "\n\n".join(text for _, text in pages_for_chunking)
        else:
            full_text = _extract_txt_text(stored_path)
            pages_for_chunking = [(None, full_text)]

        if not full_text.strip():
            raise DocumentProcessingError("Extracted policy document text is empty.")

        latest_ver = policy_repo.get_latest_policy_version(clean_title, db_path=db_path)
        new_version = latest_ver + 1

        superseded_ids: list[str] = []
        if latest_ver > 0:
            superseded_ids = policy_repo.deactivate_policy_versions(clean_title, db_path=db_path)

        policy_record = policy_repo.insert_policy(
            PolicyCreate(
                source=clean_title,
                source_type=validated_type,
                title=clean_title,
                text=full_text,
                department=department,
                owner_role=owner_role,
                status=status,
                policy_category=policy_category,
                version_number=new_version,
                is_active_version=True,
                effective_date=effective_date,
                last_reviewed_date=last_reviewed_date,
                file_name=stored_path.name,
                file_path=str(stored_path),
                file_hash=file_hash,
            ),
            db_path=db_path,
        )

        chunk_models = chunk_policy_text(
            pages_for_chunking,
            source_type=validated_type.value,
        )
        chunk_creates = [
            PolicyChunkCreate(
                policy_id=policy_record.id,
                chunk_index=c.chunk_index,
                section_number=c.section_number,
                section_title=c.section_title,
                page_number=c.page_number,
                chunk_text=c.chunk_text,
                chunk_hash=c.chunk_hash,
            )
            for c in chunk_models
        ]
        saved_chunks = policy_repo.insert_policy_chunks_bulk(chunk_creates, db_path=db_path)

        logger.info(
            "Ingested policy '%s' v%d (%d chunks).",
            clean_title,
            new_version,
            len(saved_chunks),
        )
        return PolicyIngestionResult(
            policy_id=policy_record.id,
            policy_title=clean_title,
            source_type=validated_type,
            version_number=new_version,
            file_hash=file_hash,
            ingestion_status=PolicyIngestionStatus.SUCCESS,
            total_chunks=len(saved_chunks),
            superseded_policy_ids=superseded_ids,
            stored_file_path=str(stored_path),
            warnings=warnings,
        )

    except DocumentProcessingError as exc:
        logger.error("Policy extraction failed for '%s': %s", clean_title, exc)
        return PolicyIngestionResult(
            policy_title=clean_title,
            source_type=validated_type,
            file_hash=file_hash,
            ingestion_status=PolicyIngestionStatus.FAILED,
            stored_file_path=str(stored_path),
            error_message=str(exc),
        )


def ingest_control_entry(
    *,
    control_id: str,
    title: str,
    description: str,
    source_register: str = "Enterprise Control Register",
    control_objective: str | None = None,
    department: str | None = None,
    owner_role: str | None = None,
    control_frequency: str | None = None,
    evidence_requirements: str | None = None,
    status: PolicyStatus = PolicyStatus.ACTIVE,
    db_path: Path | None = None,
) -> PolicyIngestionResult:
    """Persist a structured control-register entry as `source_type='Control'` with chunks."""
    if not control_id or not control_id.strip():
        raise ValidationError("control_id must not be empty.")
    if not title or not title.strip():
        raise ValidationError("Control title must not be empty.")
    if not description or not description.strip():
        raise ValidationError("Control description must not be empty.")

    initialize_database(db_path=db_path)
    parts = [f"Control {control_id.strip()}: {title.strip()}", description.strip()]
    if control_objective and control_objective.strip():
        parts.append(f"Objective: {control_objective.strip()}")
    if control_frequency and control_frequency.strip():
        parts.append(f"Frequency: {control_frequency.strip()}")
    if evidence_requirements and evidence_requirements.strip():
        parts.append(f"Evidence Requirements: {evidence_requirements.strip()}")
    combined_text = "\n".join(parts)

    latest_ver = policy_repo.get_latest_policy_version(
        f"{source_register.strip()}::{control_id.strip()}", db_path=db_path
    )
    new_version = latest_ver + 1
    superseded_ids: list[str] = []
    source_key = f"{source_register.strip()}::{control_id.strip()}"
    if latest_ver > 0:
        superseded_ids = policy_repo.deactivate_policy_versions(source_key, db_path=db_path)

    record = policy_repo.insert_control(
        PolicyCreate(
            source=source_key,
            source_type=PolicySourceType.CONTROL,
            section=control_id.strip(),
            control_id=control_id.strip(),
            title=title.strip(),
            text=combined_text,
            department=department,
            owner_role=owner_role,
            status=status,
            version_number=new_version,
            is_active_version=True,
            control_objective=control_objective,
            control_frequency=control_frequency,
            evidence_requirements=evidence_requirements,
        ),
        db_path=db_path,
    )

    chunk_models = chunk_policy_text([(None, combined_text)], source_type="Control")
    saved_chunks = policy_repo.insert_policy_chunks_bulk(
        [
            PolicyChunkCreate(
                policy_id=record.id,
                chunk_index=c.chunk_index,
                section_number=control_id.strip(),
                section_title=title.strip(),
                chunk_text=c.chunk_text,
                chunk_hash=c.chunk_hash,
            )
            for c in chunk_models
        ],
        db_path=db_path,
    )

    return PolicyIngestionResult(
        policy_id=record.id,
        policy_title=title.strip(),
        source_type=PolicySourceType.CONTROL,
        version_number=new_version,
        ingestion_status=PolicyIngestionStatus.SUCCESS,
        total_chunks=len(saved_chunks),
        superseded_policy_ids=superseded_ids,
    )


def list_policy_records(
    *, active_only: bool = False, db_path: Path | None = None
) -> list[PolicyRecord]:
    """Return all stored policy and control records."""
    initialize_database(db_path=db_path)
    return policy_repo.get_all_policies(active_only=active_only, db_path=db_path)


def get_chunks_for_policy(
    policy_id: str, db_path: Path | None = None
) -> list[PolicyChunkRecord]:
    """Return chunks stored in SQLite for a policy."""
    initialize_database(db_path=db_path)
    return policy_repo.get_policy_chunks_by_policy(policy_id, db_path=db_path)
