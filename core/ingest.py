"""Regulatory PDF ingestion, validation, deduplication, and SQLite orchestration (Stage 3)."""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field

from config.settings import get_settings
from core.extract import extract_pdf_pages, parse_clauses_from_pages
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.schemas import (
    Authority,
    ClauseCreate,
    ClausePageCreate,
    ClauseRecord,
    DocumentCreate,
    DocumentRecord,
    DocumentStatus,
    DocumentVersionCreate,
    PipelineRunCreate,
    PipelineRunStatus,
    generate_uuid,
)
from utils.exceptions import DocumentProcessingError
from utils.file_utils import (
    calculate_sha256_bytes,
    calculate_sha256_file,
    store_pdf_safely,
    validate_pdf_bytes,
    validate_pdf_path,
)
from utils.logger import get_logger

logger = get_logger("core.ingest")

INGESTION_STAGE_NAME = "PDF_INGESTION"


class IngestionStatus(str, Enum):
    SUCCESS = "SUCCESS"
    DUPLICATE = "DUPLICATE"
    OCR_REQUIRED = "OCR_REQUIRED"
    FAILED = "FAILED"


class IngestionResult(BaseModel):
    """Structured outcome returned after PDF validation, extraction, and persistence."""

    document_id: str | None = None
    document_title: str
    file_hash: str
    ingestion_status: IngestionStatus
    total_pages: int = 0
    pages_extracted: int = 0
    total_clauses: int = 0
    numbered_clauses: int = 0
    unnumbered_paragraphs: int = 0
    extraction_warnings: list[str] = Field(default_factory=list)
    duplicate_detected: bool = False
    pipeline_run_id: str | None = None
    stored_file_path: str | None = None
    error_message: str | None = None


def ingest_regulatory_pdf(
    source: Path | bytes,
    *,
    title: str,
    authority: Authority | str,
    file_name: str | None = None,
    document_type: str | None = None,
    reference_number: str | None = None,
    publication_date: str | None = None,
    effective_date: str | None = None,
    source_url: str | None = None,
    db_path: Path | None = None,
    circulars_dir: Path | None = None,
    max_upload_size_mb: int | None = None,
    min_text_chars_per_page: int | None = None,
    allow_retry_failed: bool = True,
) -> IngestionResult:
    """Validate, deduplicate, extract clauses from, and persist a regulatory PDF."""
    settings = get_settings()
    max_mb = max_upload_size_mb if max_upload_size_mb is not None else settings.max_upload_size_mb
    max_bytes = max_mb * 1024 * 1024
    target_circulars_dir = circulars_dir or settings.circulars_directory
    validated_authority = Authority(authority)

    # 1. Pre-registration file validation & SHA-256 hashing
    if isinstance(source, bytes):
        if not file_name:
            raise ValueError("file_name is required when ingesting PDF bytes.")
        safe_name = validate_pdf_bytes(source, file_name, max_bytes=max_bytes)
        file_hash = calculate_sha256_bytes(source)
    else:
        source_path = validate_pdf_path(Path(source), max_bytes=max_bytes)
        with source_path.open("rb") as fh:
            header = fh.read(1024)
        safe_name = validate_pdf_bytes(
            header,
            file_name or source_path.name,
            max_bytes=max_bytes,
        )
        file_hash = calculate_sha256_file(source_path)

    # 2. Duplicate check by SHA-256 hash
    existing_doc = doc_repo.find_document_by_hash(file_hash, db_path=db_path)
    if existing_doc is not None:
        if existing_doc.status != DocumentStatus.FAILED or not allow_retry_failed:
            existing_clauses = clause_repo.get_clauses_by_document(existing_doc.id, db_path=db_path)
            numbered = sum(1 for c in existing_clauses if c.clause_number is not None)
            logger.info(
                "Duplicate PDF detected by SHA-256 hash (%s); returning existing document %s.",
                file_hash[:12],
                existing_doc.id,
            )
            return IngestionResult(
                document_id=existing_doc.id,
                document_title=existing_doc.title,
                file_hash=file_hash,
                ingestion_status=IngestionStatus.DUPLICATE,
                total_clauses=len(existing_clauses),
                numbered_clauses=numbered,
                unnumbered_paragraphs=len(existing_clauses) - numbered,
                extraction_warnings=[
                    f"Document already ingested (document_id={existing_doc.id}, status={existing_doc.status.value})."
                ],
                duplicate_detected=True,
                stored_file_path=existing_doc.file_path,
            )

        # Controlled retry for a previously failed document
        logger.info("Retrying failed document %s (hash=%s).", existing_doc.id, file_hash[:12])
        clause_repo.delete_clauses_by_document(existing_doc.id, db_path=db_path)
        doc_record = doc_repo.update_document_status(
            existing_doc.id, DocumentStatus.PROCESSING, db_path=db_path
        )
        stored_path = Path(doc_record.file_path)
    else:
        # 3. Store PDF safely and register new document + initial version
        stored_path = store_pdf_safely(
            source,
            safe_name,
            target_circulars_dir,
            file_hash=file_hash,
        )
        doc_record = doc_repo.insert_document(
            DocumentCreate(
                title=title,
                authority=validated_authority,
                document_type=document_type,
                reference_number=reference_number,
                publication_date=publication_date,
                effective_date=effective_date,
                source_url=source_url,
                file_name=stored_path.name,
                file_path=str(stored_path),
                file_hash=file_hash,
                version_number=1,
                status=DocumentStatus.PROCESSING,
            ),
            db_path=db_path,
        )
        doc_repo.register_document_version(
            DocumentVersionCreate(
                document_id=doc_record.id,
                version_number=1,
                file_path=str(stored_path),
                file_hash=file_hash,
                change_description="Initial regulatory circular upload",
            ),
            db_path=db_path,
        )

    pipeline_run = doc_repo.insert_pipeline_run(
        PipelineRunCreate(
            document_id=doc_record.id,
            stage=INGESTION_STAGE_NAME,
            status=PipelineRunStatus.RUNNING,
        ),
        db_path=db_path,
    )

    try:
        # 4. Page-by-page extraction
        extraction = extract_pdf_pages(
            stored_path,
            min_chars_per_page=min_text_chars_per_page,
        )
        if extraction.ocr_required:
            error_msg = "OCR_REQUIRED: PDF contains insufficient extractable text."
            doc_repo.update_document_status(
                doc_record.id, DocumentStatus.FAILED, db_path=db_path
            )
            doc_repo.update_pipeline_run_status(
                pipeline_run.id,
                PipelineRunStatus.FAILED,
                error_message=error_msg,
                records_processed=0,
                db_path=db_path,
            )
            return IngestionResult(
                document_id=doc_record.id,
                document_title=doc_record.title,
                file_hash=file_hash,
                ingestion_status=IngestionStatus.OCR_REQUIRED,
                total_pages=extraction.total_pages,
                pages_extracted=extraction.pages_with_text,
                extraction_warnings=extraction.warnings,
                duplicate_detected=False,
                pipeline_run_id=pipeline_run.id,
                stored_file_path=str(stored_path),
                error_message=error_msg,
            )

        # 5. Hierarchical clause parsing
        parsed_result = parse_clauses_from_pages(extraction.pages)
        clause_ids = [generate_uuid() for _ in parsed_result.clauses]
        clause_creates: list[ClauseCreate] = []

        for idx, parsed_clause in enumerate(parsed_result.clauses):
            parent_uuid = (
                clause_ids[parsed_clause.parent_index]
                if parsed_clause.parent_index is not None
                else None
            )
            clause_creates.append(
                ClauseCreate(
                    id=clause_ids[idx],
                    document_id=doc_record.id,
                    parent_clause_id=parent_uuid,
                    clause_number=parsed_clause.clause_number,
                    page_number=parsed_clause.start_page,
                    end_page=parsed_clause.end_page,
                    clause_text=parsed_clause.raw_text,
                    normalized_text=parsed_clause.normalized_text,
                    clause_type=parsed_clause.clause_type,
                    extraction_method="pymupdf_rule_parser_v1",
                    sequence_order=parsed_clause.sequence_order,
                )
            )

        # 6. Atomic clause persistence
        saved_clauses = clause_repo.insert_clauses_bulk(clause_creates, db_path=db_path)
        clause_page_creates = [
            ClausePageCreate(
                clause_id=clause_ids[idx],
                document_id=doc_record.id,
                page_number=page_num,
                page_text=page_text,
            )
            for idx, parsed_clause in enumerate(parsed_result.clauses)
            for page_num, page_text in parsed_clause.page_texts.items()
            if page_text.strip()
        ]
        if clause_page_creates:
            clause_repo.insert_clause_pages_bulk(clause_page_creates, db_path=db_path)

        # 7. Finalize statuses
        doc_repo.update_document_status(
            doc_record.id, DocumentStatus.PROCESSED, db_path=db_path
        )
        doc_repo.update_pipeline_run_status(
            pipeline_run.id,
            PipelineRunStatus.COMPLETED,
            records_processed=len(saved_clauses),
            db_path=db_path,
        )

        combined_warnings = [*extraction.warnings, *parsed_result.warnings]
        logger.info(
            "Ingested document %s (%d pages, %d clauses).",
            doc_record.id,
            extraction.total_pages,
            len(saved_clauses),
        )
        return IngestionResult(
            document_id=doc_record.id,
            document_title=doc_record.title,
            file_hash=file_hash,
            ingestion_status=IngestionStatus.SUCCESS,
            total_pages=extraction.total_pages,
            pages_extracted=extraction.pages_with_text,
            total_clauses=len(saved_clauses),
            numbered_clauses=parsed_result.numbered_clauses,
            unnumbered_paragraphs=parsed_result.unnumbered_paragraphs,
            extraction_warnings=combined_warnings,
            duplicate_detected=False,
            pipeline_run_id=pipeline_run.id,
            stored_file_path=str(stored_path),
        )

    except DocumentProcessingError as exc:
        logger.error("Document processing failed for %s: %s", doc_record.id, exc)
        doc_repo.update_document_status(doc_record.id, DocumentStatus.FAILED, db_path=db_path)
        doc_repo.update_pipeline_run_status(
            pipeline_run.id,
            PipelineRunStatus.FAILED,
            error_message=str(exc),
            db_path=db_path,
        )
        return IngestionResult(
            document_id=doc_record.id,
            document_title=doc_record.title,
            file_hash=file_hash,
            ingestion_status=IngestionStatus.FAILED,
            extraction_warnings=[str(exc)],
            duplicate_detected=False,
            pipeline_run_id=pipeline_run.id,
            stored_file_path=str(stored_path),
            error_message=str(exc),
        )
    except Exception as exc:
        logger.exception("Unexpected ingestion failure for %s: %s", doc_record.id, exc)
        doc_repo.update_document_status(doc_record.id, DocumentStatus.FAILED, db_path=db_path)
        doc_repo.update_pipeline_run_status(
            pipeline_run.id,
            PipelineRunStatus.FAILED,
            error_message=str(exc),
            db_path=db_path,
        )
        raise


def ensure_ingestion_ready(db_path: Path | None = None) -> Path:
    """Ensure the SQLite database and schema migrations are initialized."""
    return initialize_database(db_path=db_path)


def list_ingested_documents(db_path: Path | None = None) -> list[DocumentRecord]:
    """Return all registered regulatory documents."""
    ensure_ingestion_ready(db_path=db_path)
    return doc_repo.get_all_documents(db_path=db_path)


def get_document_clauses(
    document_id: str, db_path: Path | None = None
) -> list[ClauseRecord]:
    """Return extracted clauses for a regulatory document in extraction order."""
    ensure_ingestion_ready(db_path=db_path)
    return clause_repo.get_clauses_by_document(document_id, db_path=db_path)
