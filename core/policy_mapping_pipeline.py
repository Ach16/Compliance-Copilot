"""End-to-end Stage 6 policy mapping orchestration and SQLite persistence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.embeddings import EmbeddingProvider
from config.settings import get_settings
from core.llm import LLMService, get_llm_service
from core.policy_mapper import ObligationMappingEvaluation, map_obligation_to_policies
from core.policy_vector_store import PolicyVectorStore
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    CoverageStatus,
    EvidenceVerificationStatus,
    ObligationPolicyMappingCreate,
    ObligationPolicyMappingRecord,
    ObligationRecord,
    PipelineRunCreate,
    PipelineRunStatus,
)
from utils.exceptions import LLMNotConfiguredError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.policy_mapping_pipeline")

POLICY_MAPPING_STAGE = "POLICY_MAPPING"


class MappingFailureRecord(BaseModel):
    obligation_id: str
    error: str


class PolicyMappingSummary(BaseModel):
    """Structured execution summary for Stage 6 policy mapping runs."""

    document_id: str | None = None
    pipeline_run_ids: list[str] = Field(default_factory=list)
    status: PipelineRunStatus
    mapping_version: str
    total_obligations_considered: int = 0
    obligations_processed: int = 0
    obligations_skipped_existing: int = 0
    total_chunks_retrieved: int = 0
    total_mappings_created: int = 0
    full_coverage_count: int = 0
    partial_coverage_count: int = 0
    no_coverage_count: int = 0
    unclear_count: int = 0
    not_applicable_count: int = 0
    evidence_verification_failures: int = 0
    failed_obligations: list[MappingFailureRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _persist_evaluation_mappings(
    evaluation: ObligationMappingEvaluation,
    *,
    mapping_version: str,
    db_path: Path | None,
) -> list[ObligationPolicyMappingRecord]:
    """Persist one or more policy/control mappings from an evaluated obligation."""
    chunks_by_id = {c.chunk_id: c for c in evaluation.retrieved_chunks}
    saved: list[ObligationPolicyMappingRecord] = []

    # Group verified evidence by policy_id so multiple policies map to one obligation
    # without violating (obligation_id, policy_id, mapping_version) uniqueness.
    evidence_by_policy: dict[str, list] = {}
    for ev in evaluation.verified_evidence:
        if ev.policy_id in {c.policy_id for c in evaluation.retrieved_chunks}:
            evidence_by_policy.setdefault(ev.policy_id, []).append(ev)

    if evidence_by_policy:
        for policy_id, ev_list in evidence_by_policy.items():
            # Prefer exact-match verified item if multiple chunks from same policy were cited
            ev_list_sorted = sorted(
                ev_list,
                key=lambda item: (
                    item.verification_status == EvidenceVerificationStatus.EXACT_MATCH,
                    item.similarity_score or 0.0,
                ),
                reverse=True,
            )
            primary_ev = ev_list_sorted[0]
            chunk_meta = chunks_by_id.get(primary_ev.chunk_id)
            retrieval_sim = chunk_meta.similarity_score if chunk_meta else None
            quotes_joined = " | ".join(e.original_quotation for e in ev_list_sorted if e.original_quotation)

            rec = policy_repo.insert_obligation_policy_mapping(
                ObligationPolicyMappingCreate(
                    obligation_id=evaluation.obligation_id,
                    policy_id=policy_id,
                    chunk_id=primary_ev.chunk_id,
                    policy_version=primary_ev.policy_version,
                    section_reference=primary_ev.section_reference,
                    source_page_number=primary_ev.page_number,
                    similarity_score=retrieval_sim,
                    coverage_status=evaluation.coverage_status,
                    evidence_quote=quotes_joined or primary_ev.original_quotation,
                    evidence_verification_status=primary_ev.verification_status,
                    evidence_similarity_score=primary_ev.similarity_score,
                    mapping_reason=evaluation.coverage_explanation,
                    covered_components=evaluation.covered_components,
                    uncovered_components=evaluation.uncovered_components,
                    uncertainties=evaluation.uncertainties,
                    conflicting_evidence=evaluation.conflicting_evidence,
                    requires_review=evaluation.requires_review,
                    mapping_version=mapping_version,
                    is_current=True,
                ),
                db_path=db_path,
            )
            saved.append(rec)
    elif evaluation.retrieved_chunks:
        # No supporting citations returned (e.g., NO_COVERAGE or UNCLEAR); link top retrieved candidate
        # with MISSING_EVIDENCE / review flag so traceability to evaluated chunks is retained.
        seen_policies: set[str] = set()
        for chunk in evaluation.retrieved_chunks:
            if chunk.policy_id in seen_policies:
                continue
            seen_policies.add(chunk.policy_id)
            rec = policy_repo.insert_obligation_policy_mapping(
                ObligationPolicyMappingCreate(
                    obligation_id=evaluation.obligation_id,
                    policy_id=chunk.policy_id,
                    chunk_id=chunk.chunk_id,
                    policy_version=chunk.policy_version,
                    section_reference=chunk.section_number or chunk.section_title,
                    source_page_number=chunk.page_number,
                    similarity_score=chunk.similarity_score,
                    coverage_status=evaluation.coverage_status,
                    evidence_quote=None,
                    evidence_verification_status=EvidenceVerificationStatus.MISSING_EVIDENCE,
                    evidence_similarity_score=None,
                    mapping_reason=evaluation.coverage_explanation,
                    covered_components=evaluation.covered_components,
                    uncovered_components=evaluation.uncovered_components,
                    uncertainties=evaluation.uncertainties,
                    conflicting_evidence=evaluation.conflicting_evidence,
                    requires_review=True,
                    mapping_version=mapping_version,
                    is_current=True,
                ),
                db_path=db_path,
            )
            saved.append(rec)

    return saved


def run_policy_mapping(
    document_id: str | None = None,
    obligation_ids: list[str] | None = None,
    *,
    top_k: int | None = None,
    min_similarity: float | None = None,
    filters: dict[str, Any] | None = None,
    force_reprocess: bool = False,
    mapping_version: str | None = None,
    db_path: Path | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    llm_service: LLMService | None = None,
) -> PolicyMappingSummary:
    """Run Stage 6 evidence retrieval, Gemini mapping, verification, and persistence."""
    if not document_id and not obligation_ids:
        raise ValidationError("Either document_id or obligation_ids must be provided.")

    initialize_database(db_path=db_path)
    settings = get_settings()
    eff_version = (mapping_version or settings.policy_mapping_version).strip()
    service = llm_service or get_llm_service(settings)

    # Collect target obligations
    target_obligations: list[ObligationRecord] = []
    if document_id:
        doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
        if doc is None:
            raise ValidationError(f"Document not found: {document_id}")
        doc_obligations = obligation_repo.get_obligations_by_document(document_id, db_path=db_path)
        if obligation_ids is not None:
            wanted = set(obligation_ids)
            target_obligations = [o for o in doc_obligations if o.id in wanted]
        else:
            target_obligations = doc_obligations
    else:
        for oid in obligation_ids or []:
            obl = obligation_repo.get_obligation_by_id(oid, db_path=db_path)
            if obl is None:
                raise ValidationError(f"Obligation not found: {oid}")
            target_obligations.append(obl)

    if not target_obligations:
        raise ValidationError("No eligible obligations found for policy mapping.")

    # Check LLM readiness if policies exist in vector store
    store = vector_store or PolicyVectorStore()
    active_policies = policy_repo.get_all_policies(active_only=True, db_path=db_path)
    if active_policies and store.count() > 0 and not service.get_health_status().available:
        raise LLMNotConfiguredError(
            service.get_health_status().status_message
            or "Gemini LLM service is unavailable; policy mapping cannot proceed."
        )

    # Open pipeline_runs entry when mapping for a document
    run_ids: list[str] = []
    primary_run_id: str | None = None
    if document_id:
        run_rec = doc_repo.insert_pipeline_run(
            PipelineRunCreate(
                document_id=document_id,
                stage=POLICY_MAPPING_STAGE,
                status=PipelineRunStatus.RUNNING,
            ),
            db_path=db_path,
        )
        primary_run_id = run_rec.id
        run_ids.append(primary_run_id)

    processed_count = 0
    skipped_existing = 0
    total_chunks_retrieved = 0
    total_mappings_created = 0
    full_cnt = 0
    partial_cnt = 0
    no_cov_cnt = 0
    unclear_cnt = 0
    not_app_cnt = 0
    ev_failures = 0
    failed_list: list[MappingFailureRecord] = []
    all_warnings: list[str] = []

    for obl in target_obligations:
        existing_for_obl = policy_repo.get_mappings_by_obligation(obl.id, db_path=db_path)
        existing_same_ver = [m for m in existing_for_obl if m.mapping_version == eff_version]

        if existing_same_ver and not force_reprocess:
            skipped_existing += 1
            continue

        try:
            evaluation = map_obligation_to_policies(
                obl.id,
                top_k=top_k,
                min_similarity=min_similarity,
                filters=filters,
                db_path=db_path,
                vector_store=store,
                embedding_provider=embedding_provider,
                llm_service=service,
            )

            if force_reprocess and existing_same_ver:
                policy_repo.delete_mappings_for_obligation_version(
                    obl.id, eff_version, db_path=db_path
                )
            elif existing_for_obl:
                policy_repo.mark_mappings_historical(obl.id, db_path=db_path)

            saved_mappings = _persist_evaluation_mappings(
                evaluation,
                mapping_version=eff_version,
                db_path=db_path,
            )

            processed_count += 1
            total_chunks_retrieved += len(evaluation.retrieved_chunks)
            total_mappings_created += len(saved_mappings)
            ev_failures += evaluation.evidence_verification_failures
            all_warnings.extend(evaluation.warnings)

            if evaluation.coverage_status == CoverageStatus.FULL_COVERAGE:
                full_cnt += 1
            elif evaluation.coverage_status == CoverageStatus.PARTIAL_COVERAGE:
                partial_cnt += 1
            elif evaluation.coverage_status == CoverageStatus.NO_COVERAGE:
                no_cov_cnt += 1
            elif evaluation.coverage_status == CoverageStatus.UNCLEAR:
                unclear_cnt += 1
            elif evaluation.coverage_status == CoverageStatus.NOT_APPLICABLE:
                not_app_cnt += 1

        except Exception as exc:
            logger.exception("Policy mapping failed for obligation %s: %s", obl.id, exc)
            failed_list.append(MappingFailureRecord(obligation_id=obl.id, error=str(exc)))

    attempted = processed_count + len(failed_list)
    if failed_list and processed_count == 0:
        final_status = PipelineRunStatus.FAILED
        err_msg = "; ".join(f"{f.obligation_id}: {f.error}" for f in failed_list)
    elif failed_list:
        final_status = PipelineRunStatus.PARTIALLY_COMPLETED
        err_msg = f"{len(failed_list)}/{attempted} obligation mapping(s) failed."
    else:
        final_status = PipelineRunStatus.COMPLETED
        err_msg = None

    metrics_payload = {
        "mapping_version": eff_version,
        "obligations_considered": len(target_obligations),
        "obligations_processed": processed_count,
        "obligations_skipped_existing": skipped_existing,
        "chunks_retrieved": total_chunks_retrieved,
        "mappings_created": total_mappings_created,
        "full_coverage_count": full_cnt,
        "partial_coverage_count": partial_cnt,
        "no_coverage_count": no_cov_cnt,
        "unclear_count": unclear_cnt,
        "not_applicable_count": not_app_cnt,
        "evidence_verification_failures": ev_failures,
        "failed_obligations": [f.model_dump() for f in failed_list],
    }

    if primary_run_id is not None:
        doc_repo.update_pipeline_run_status(
            primary_run_id,
            final_status,
            records_processed=total_mappings_created,
            error_message=err_msg,
            details_json=json.dumps(metrics_payload),
            db_path=db_path,
        )

    return PolicyMappingSummary(
        document_id=document_id,
        pipeline_run_ids=run_ids,
        status=final_status,
        mapping_version=eff_version,
        total_obligations_considered=len(target_obligations),
        obligations_processed=processed_count,
        obligations_skipped_existing=skipped_existing,
        total_chunks_retrieved=total_chunks_retrieved,
        total_mappings_created=total_mappings_created,
        full_coverage_count=full_cnt,
        partial_coverage_count=partial_cnt,
        no_coverage_count=no_cov_cnt,
        unclear_count=unclear_cnt,
        not_applicable_count=not_app_cnt,
        evidence_verification_failures=ev_failures,
        failed_obligations=failed_list,
        warnings=all_warnings,
    )


def get_document_mapping_view_data(
    document_id: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble persisted mappings, obligations, clauses, and policies for Streamlit display."""
    initialize_database(db_path=db_path)
    doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
    obligations = obligation_repo.get_obligations_by_document(document_id, db_path=db_path)
    clauses = clause_repo.get_clauses_by_document(document_id, db_path=db_path)
    mappings = policy_repo.get_mappings_by_document(document_id, current_only=True, db_path=db_path)
    policies = policy_repo.get_all_policies(active_only=False, db_path=db_path)
    return {
        "document": doc,
        "obligations": {o.id: o for o in obligations},
        "clauses": {c.id: c for c in clauses},
        "mappings": mappings,
        "policies": {p.id: p for p in policies},
    }


def get_policy_index_consistency(db_path: Path | None = None):
    """Inspect consistency between SQLite active policy chunks and the vector index."""
    initialize_database(db_path=db_path)
    store = PolicyVectorStore()
    return store.check_consistency(db_path=db_path)


def reindex_active_policies(
    *,
    force: bool = False,
    db_path: Path | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_provider: EmbeddingProvider | None = None,
) -> dict[str, int]:
    """Explicitly rebuild or reconcile vector embeddings from SQLite policy chunks."""
    initialize_database(db_path=db_path)
    store = vector_store or PolicyVectorStore()
    return store.reindex_all_active_policies(
        embedding_provider=embedding_provider,
        db_path=db_path,
        force=force,
    )
