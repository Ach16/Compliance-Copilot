"""Stage 5 regulatory obligation extraction orchestrator."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from ai.models import ExtractedObligation, ObligationExtractionResponse
from ai.prompt_manager import PromptManager
from config.settings import get_settings
from core.citation_verifier import verify_obligation_citation
from core.llm import LLMService, get_llm_service
from core.obligation_deduplicator import check_duplicate_obligation
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    ClausePageRecord,
    ClauseRecord,
    DocumentRecord,
    ObligationCreate,
    ObligationRecord,
    ObligationType,
    PipelineRunCreate,
    PipelineRunStatus,
)
from utils.exceptions import LLMNotConfiguredError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.obligation_extractor")

EXTRACTION_STAGE_NAME = "OBLIGATION_EXTRACTION"

_EXTRACTION_PROGRESS: dict[str, dict[str, object]] = {}


def get_extraction_progress(document_id: str) -> dict[str, object]:
    """Return live progress for an in-flight or recently completed obligation extraction run."""
    return dict(
        _EXTRACTION_PROGRESS.get(
            document_id,
            {
                "document_id": document_id,
                "status": "IDLE",
                "current_batch": 0,
                "total_batches": 0,
                "clauses_processed": 0,
                "total_clauses": 0,
                "obligations_extracted": 0,
                "failed_batches": 0,
                "message": "",
            },
        )
    )


class BatchError(BaseModel):
    """Details of a single batch failure during obligation extraction."""

    batch_index: int = Field(ge=1)
    clause_ids: list[str]
    error: str


class ObligationExtractionSummary(BaseModel):
    """Structured summary returned after running obligation extraction for a document."""

    document_id: str
    document_title: str
    pipeline_run_id: str
    status: PipelineRunStatus
    extraction_version: str
    clauses_considered: int = 0
    clauses_processed: int = 0
    total_batches: int = 0
    failed_batches: int = 0
    obligations_extracted: int = 0
    obligations_skipped_idempotent: int = 0
    potential_duplicates: int = 0
    type_counts: dict[str, int] = Field(default_factory=dict)
    exact_citations: int = 0
    probable_citations: int = 0
    unverified_citations: int = 0
    missing_citations: int = 0
    ambiguous_obligations: int = 0
    batch_errors: list[BatchError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class _ClauseChunk(BaseModel):
    clause: ClauseRecord
    chunk_text: str
    chunk_index: int = 1
    total_chunks: int = 1


def _split_oversized_clause(clause: ClauseRecord, max_chars: int) -> list[_ClauseChunk]:
    """Split a clause only if it exceeds `max_chars`, preserving clause ID and context."""
    text = clause.clause_text.strip()
    if len(text) <= max_chars:
        return [_ClauseChunk(clause=clause, chunk_text=text)]

    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    chunks_text: list[str] = []
    current_parts: list[str] = []
    current_len = 0

    for part in sentences:
        part_clean = part.strip()
        if not part_clean:
            continue
        if len(part_clean) > max_chars:
            if current_parts:
                chunks_text.append(" ".join(current_parts))
                current_parts = []
                current_len = 0
            for start in range(0, len(part_clean), max_chars):
                chunks_text.append(part_clean[start : start + max_chars])
            continue

        if current_len + len(part_clean) + 1 > max_chars and current_parts:
            chunks_text.append(" ".join(current_parts))
            current_parts = [part_clean]
            current_len = len(part_clean)
        else:
            current_parts.append(part_clean)
            current_len += len(part_clean) + 1

    if current_parts:
        chunks_text.append(" ".join(current_parts))

    total = len(chunks_text)
    return [
        _ClauseChunk(
            clause=clause,
            chunk_text=chunk,
            chunk_index=idx,
            total_chunks=total,
        )
        for idx, chunk in enumerate(chunks_text, start=1)
    ]


def _build_batches(
    clauses: list[ClauseRecord],
    *,
    batch_size: int,
    max_batch_chars: int,
    max_clause_chars: int,
) -> list[list[_ClauseChunk]]:
    """Group eligible clauses into size-bounded batches."""
    all_chunks: list[_ClauseChunk] = []
    for clause in clauses:
        all_chunks.extend(_split_oversized_clause(clause, max_clause_chars))

    batches: list[list[_ClauseChunk]] = []
    current_batch: list[_ClauseChunk] = []
    current_chars = 0

    for chunk in all_chunks:
        chunk_len = len(chunk.chunk_text)
        if current_batch and (
            len(current_batch) >= batch_size or current_chars + chunk_len > max_batch_chars
        ):
            batches.append(current_batch)
            current_batch = []
            current_chars = 0
        current_batch.append(chunk)
        current_chars += chunk_len

    if current_batch:
        batches.append(current_batch)
    return batches


def _format_batch_clauses_context(batch: list[_ClauseChunk]) -> str:
    blocks: list[str] = []
    for item in batch:
        c = item.clause
        part_note = (
            f" (Part {item.chunk_index}/{item.total_chunks})" if item.total_chunks > 1 else ""
        )
        blocks.append(
            f"[Clause ID: {c.id} | Clause Number: {c.clause_number or 'Unnumbered'} | "
            f"Start Page: {c.page_number} | End Page: {c.end_page or c.page_number}{part_note}]\n"
            f"{item.chunk_text}"
        )
    return "\n\n---\n\n".join(blocks)


def _resolve_source_clause(
    extracted: ExtractedObligation,
    batch: list[_ClauseChunk],
) -> ClauseRecord | None:
    """Resolve an extracted obligation back to its originating ClauseRecord."""
    by_id = {item.clause.id: item.clause for item in batch}
    if extracted.source_clause_id and extracted.source_clause_id in by_id:
        return by_id[extracted.source_clause_id]

    if extracted.source_clause_number:
        target_num = extracted.source_clause_number.strip()
        for item in batch:
            if item.clause.clause_number and item.clause.clause_number.strip() == target_num:
                return item.clause

    norm_quote = " ".join(extracted.source_quote.split()).lower()
    if norm_quote:
        for item in batch:
            norm_clause = " ".join(item.clause.clause_text.split()).lower()
            if norm_quote in norm_clause:
                return item.clause

    unique_clauses = list(by_id.values())
    if len(unique_clauses) == 1:
        return unique_clauses[0]

    return None


def extract_obligations(
    document_id: str,
    *,
    clause_ids: list[str] | None = None,
    force_reprocess: bool = False,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    prompt_manager: PromptManager | None = None,
    batch_size: int | None = None,
    max_batch_chars: int | None = None,
    max_clause_chars: int | None = None,
) -> ObligationExtractionSummary:
    """Extract, classify, verify citations for, deduplicate, and persist obligations for a document."""
    if not document_id or not document_id.strip():
        raise ValidationError("document_id must not be empty.")

    initialize_database(db_path=db_path)
    doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
    if doc is None:
        raise ValidationError(f"Document not found: {document_id}")

    settings = get_settings()
    service = llm_service or get_llm_service(settings)
    health = service.get_health_status()
    if not health.available:
        raise LLMNotConfiguredError(
            health.status_message
            or "Gemini LLM service is unavailable; obligation extraction cannot proceed."
        )

    all_doc_clauses = clause_repo.get_clauses_by_document(document_id, db_path=db_path)
    if clause_ids is not None:
        requested = set(clause_ids)
        selected_clauses = [c for c in all_doc_clauses if c.id in requested]
    else:
        selected_clauses = all_doc_clauses

    eligible_clauses = [c for c in selected_clauses if c.clause_text and c.clause_text.strip()]
    if not eligible_clauses:
        raise ValidationError(
            f"No eligible non-empty clauses found for document '{doc.title}' ({document_id})."
        )

    if force_reprocess:
        deleted = obligation_repo.delete_obligations_by_document(document_id, db_path=db_path)
        logger.info("Force reprocess cleared %d prior obligation(s) for document %s.", deleted, document_id)

    eff_batch_size = batch_size or settings.obligation_batch_size
    eff_max_batch_chars = max_batch_chars or settings.obligation_max_batch_chars
    eff_max_clause_chars = max_clause_chars or settings.obligation_max_clause_chars
    extraction_version = settings.obligation_extraction_version

    batches = _build_batches(
        eligible_clauses,
        batch_size=eff_batch_size,
        max_batch_chars=eff_max_batch_chars,
        max_clause_chars=eff_max_clause_chars,
    )

    run_record = doc_repo.insert_pipeline_run(
        PipelineRunCreate(
            document_id=document_id,
            stage=EXTRACTION_STAGE_NAME,
            status=PipelineRunStatus.RUNNING,
        ),
        db_path=db_path,
    )

    pm = prompt_manager or PromptManager()
    doc_clause_pages = clause_repo.get_clause_pages_by_document(document_id, db_path=db_path)
    pages_by_clause_id: dict[str, list[ClausePageRecord]] = {}
    for cp in doc_clause_pages:
        pages_by_clause_id.setdefault(cp.clause_id, []).append(cp)

    existing_obligations: list[ObligationRecord] = obligation_repo.get_obligations_by_document(
        document_id, db_path=db_path
    )
    pdf_path = Path(doc.file_path) if doc.file_path else None

    clauses_processed_ids: set[str] = set()
    batch_errors: list[BatchError] = []
    warnings: list[str] = []
    skipped_idempotent = 0
    potential_duplicates = 0
    type_counts: dict[str, int] = {}
    exact_count = 0
    probable_count = 0
    unverified_count = 0
    missing_count = 0
    ambiguous_count = 0
    total_extracted = 0

    _EXTRACTION_PROGRESS[document_id] = {
        "document_id": document_id,
        "status": "RUNNING",
        "current_batch": 0,
        "total_batches": len(batches),
        "clauses_processed": 0,
        "total_clauses": len(eligible_clauses),
        "obligations_extracted": 0,
        "failed_batches": 0,
        "message": f"Starting extraction across {len(batches)} batch(es) ({len(eligible_clauses)} clauses)...",
    }

    for batch_idx, batch in enumerate(batches, start=1):
        _EXTRACTION_PROGRESS[document_id].update({
            "current_batch": batch_idx,
            "message": f"Analyzing batch {batch_idx} of {len(batches)}...",
        })
        batch_clause_ids = list(dict.fromkeys(item.clause.id for item in batch))
        clauses_context = _format_batch_clauses_context(batch)
        rendered_prompt = pm.render_prompt(
            "obligation_extraction.txt",
            {
                "document_title": doc.title,
                "authority": doc.authority.value,
                "reference_number": doc.reference_number or "Not Specified",
                "clauses_context": clauses_context,
            },
        )

        llm_resp = service.generate_structured(
            rendered_prompt,
            ObligationExtractionResponse,
        )
        if not llm_resp.success or llm_resp.parsed_data is None:
            err_detail = llm_resp.error or "; ".join(llm_resp.validation_errors) or "LLM batch failed."
            logger.error(
                "Obligation extraction batch %d/%d failed for document %s: %s",
                batch_idx,
                len(batches),
                document_id,
                err_detail,
            )
            batch_errors.append(
                BatchError(batch_index=batch_idx, clause_ids=batch_clause_ids, error=err_detail)
            )
            continue

        to_persist: list[tuple[ObligationCreate, CitationStatus, float | None, int | None]] = []

        for extracted in llm_resp.parsed_data.obligations:
            if extracted.obligation_type == ObligationType.NON_ACTIONABLE:
                continue

            source_clause = _resolve_source_clause(extracted, batch)
            if source_clause is None:
                warn_msg = (
                    f"Batch {batch_idx}: could not resolve source clause for extracted obligation "
                    f"'{extracted.requirement[:60]}...'; skipped to preserve traceability."
                )
                warnings.append(warn_msg)
                logger.warning(warn_msg)
                continue

            # Independent Python citation verification (never trust LLM for citation status)
            verification = verify_obligation_citation(
                extracted.source_quote,
                source_clause,
                clause_pages=pages_by_clause_id.get(source_clause.id),
                document_pdf_path=pdf_path,
            )

            # Deterministic deduplication & idempotency check
            dedup = check_duplicate_obligation(
                document_id=document_id,
                clause_id=source_clause.id,
                requirement=extracted.requirement,
                source_quote=extracted.source_quote,
                obligation_type=extracted.obligation_type,
                applicable_entity=extracted.applicable_entity,
                applicability_conditions=extracted.applicability_conditions,
                deadline_text=extracted.deadline_text,
                deadline_date=extracted.deadline_date,
                deadline_type=extracted.deadline_type,
                extraction_version=extraction_version,
                existing_obligations=existing_obligations,
            )

            if dedup.is_exact_idempotent:
                skipped_idempotent += 1
                continue

            # Flag uncertainty if citation is unverified/probable or applicability unclear
            ambiguity_flag = extracted.ambiguity_flag
            ambiguity_reasons: list[str] = []
            if extracted.ambiguity_reason:
                ambiguity_reasons.append(extracted.ambiguity_reason)
            if verification.citation_status in {
                CitationStatus.PROBABLE_MATCH,
                CitationStatus.UNVERIFIED,
                CitationStatus.MISSING_CITATION,
            }:
                ambiguity_reasons.append(verification.verification_notes)

            app_status = extracted.applicability_scope
            if app_status == ApplicabilityStatus.UNKNOWN and not extracted.applicable_entity:
                app_status = ApplicabilityStatus.REQUIRES_REVIEW

            create_model = ObligationCreate(
                clause_id=source_clause.id,
                requirement=extracted.requirement,
                obligation_type=extracted.obligation_type,
                regulatory_action=extracted.regulatory_action,
                applicable_entity=extracted.applicable_entity,
                applicability_conditions=extracted.applicability_conditions,
                applicability_status=app_status,
                deadline_text=extracted.deadline_text,
                deadline_date=extracted.deadline_date,
                deadline_type=extracted.deadline_type,
                responsible_function=extracted.responsible_function,
                source_quote=extracted.source_quote,
                citation_status=CitationStatus.PENDING,
                source_page_number=verification.source_page_number,
                ambiguity_flag=ambiguity_flag,
                ambiguity_reason="; ".join(ambiguity_reasons) if ambiguity_reasons else None,
                duplicate_flag=dedup.duplicate_flag,
                duplicate_of=dedup.duplicate_of,
                idempotency_key=dedup.idempotency_key,
                extraction_version=extraction_version,
            )
            to_persist.append(
                (
                    create_model,
                    verification.citation_status,
                    verification.similarity_score,
                    verification.source_page_number,
                )
            )

        # Persist completed batch immediately in its own atomic transaction
        if to_persist:
            saved_batch = obligation_repo.insert_obligations_with_verification(
                to_persist, db_path=db_path
            )
            existing_obligations.extend(saved_batch)

            for saved in saved_batch:
                total_extracted += 1
                type_key = saved.obligation_type.value
                type_counts[type_key] = type_counts.get(type_key, 0) + 1
                if saved.duplicate_flag:
                    potential_duplicates += 1
                if saved.ambiguity_flag:
                    ambiguous_count += 1
                if saved.citation_status == CitationStatus.EXACT_MATCH:
                    exact_count += 1
                elif saved.citation_status == CitationStatus.PROBABLE_MATCH:
                    probable_count += 1
                elif saved.citation_status == CitationStatus.UNVERIFIED:
                    unverified_count += 1
                elif saved.citation_status == CitationStatus.MISSING_CITATION:
                    missing_count += 1

        clauses_processed_ids.update(batch_clause_ids)
        _EXTRACTION_PROGRESS[document_id].update({
            "clauses_processed": len(clauses_processed_ids),
            "obligations_extracted": total_extracted,
            "failed_batches": len(batch_errors),
        })

    total_batches = len(batches)
    failed_batches = len(batch_errors)
    if failed_batches == 0:
        final_status = PipelineRunStatus.COMPLETED
        err_summary = None
    elif failed_batches < total_batches:
        final_status = PipelineRunStatus.PARTIALLY_COMPLETED
        err_summary = f"{failed_batches}/{total_batches} extraction batch(es) failed."
    else:
        final_status = PipelineRunStatus.FAILED
        err_summary = "; ".join(be.error for be in batch_errors)

    doc_repo.update_pipeline_run_status(
        run_record.id,
        final_status,
        records_processed=total_extracted,
        clauses_processed=len(clauses_processed_ids),
        obligations_extracted=total_extracted,
        exact_citations=exact_count,
        probable_citations=probable_count,
        unverified_citations=unverified_count + missing_count,
        ambiguous_obligations=ambiguous_count,
        error_message=err_summary,
        db_path=db_path,
    )

    logger.info(
        "Obligation extraction finished for %s (status=%s, extracted=%d, exact=%d, probable=%d, unverified=%d).",
        document_id,
        final_status.value,
        total_extracted,
        exact_count,
        probable_count,
        unverified_count + missing_count,
    )

    _EXTRACTION_PROGRESS[document_id].update({
        "status": final_status.value,
        "current_batch": total_batches,
        "clauses_processed": len(clauses_processed_ids),
        "obligations_extracted": total_extracted,
        "failed_batches": failed_batches,
        "message": err_summary or f"Completed: {total_extracted} obligation(s) extracted.",
    })

    return ObligationExtractionSummary(
        document_id=document_id,
        document_title=doc.title,
        pipeline_run_id=run_record.id,
        status=final_status,
        extraction_version=extraction_version,
        clauses_considered=len(eligible_clauses),
        clauses_processed=len(clauses_processed_ids),
        total_batches=total_batches,
        failed_batches=failed_batches,
        obligations_extracted=total_extracted,
        obligations_skipped_idempotent=skipped_idempotent,
        potential_duplicates=potential_duplicates,
        type_counts=type_counts,
        exact_citations=exact_count,
        probable_citations=probable_count,
        unverified_citations=unverified_count,
        missing_citations=missing_count,
        ambiguous_obligations=ambiguous_count,
        batch_errors=batch_errors,
        warnings=warnings,
    )


def list_documents_with_clause_counts(
    db_path: Path | None = None,
) -> list[tuple[DocumentRecord, int]]:
    """Return ingested documents paired with their extracted clause count."""
    initialize_database(db_path=db_path)
    docs = doc_repo.get_all_documents(db_path=db_path)
    return [
        (doc, len(clause_repo.get_clauses_by_document(doc.id, db_path=db_path)))
        for doc in docs
    ]


def get_document_obligations_and_clauses(
    document_id: str,
    db_path: Path | None = None,
) -> tuple[list[ObligationRecord], dict[str, ClauseRecord]]:
    """Return all obligations for a document alongside a lookup map of source clauses."""
    initialize_database(db_path=db_path)
    obligations = obligation_repo.get_obligations_by_document(document_id, db_path=db_path)
    clauses = clause_repo.get_clauses_by_document(document_id, db_path=db_path)
    return obligations, {c.id: c for c in clauses}
