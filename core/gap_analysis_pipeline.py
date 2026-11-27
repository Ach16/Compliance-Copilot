"""End-to-end Stage 7 gap analysis orchestration, caching, and SQLite persistence."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config.settings import Settings, get_settings
from core.gap import GapAnalysisResult, analyze_obligation_gap
from core.llm import LLMService, get_llm_service
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    FindingCreate,
    FindingEvidenceCreate,
    FindingRecord,
    FindingStatus,
    ObligationRecord,
    PipelineRunCreate,
    PipelineRunStatus,
    ReviewState,
    SeverityLevel,
)
from utils.exceptions import ValidationError
from utils.logger import get_logger

logger = get_logger("core.gap_analysis_pipeline")

GAP_ANALYSIS_STAGE = "GAP_ANALYSIS"


class GapAnalysisFailure(BaseModel):
    obligation_id: str
    error: str


class GapAnalysisSummary(BaseModel):
    """Structured execution summary for Stage 7 gap analysis runs."""

    document_id: str | None = None
    pipeline_run_ids: list[str] = Field(default_factory=list)
    status: PipelineRunStatus
    analysis_version: str
    total_obligations_considered: int = 0
    obligations_processed: int = 0
    obligations_skipped_existing: int = 0
    total_findings_created: int = 0
    compliant_count: int = 0
    partial_count: int = 0
    non_compliant_count: int = 0
    no_policy_count: int = 0
    manual_check_count: int = 0
    not_applicable_count: int = 0
    critical_count: int = 0
    high_count: int = 0
    medium_count: int = 0
    low_count: int = 0
    failed_analyses: list[GapAnalysisFailure] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _compute_finding_idempotency_key(
    *,
    obligation: ObligationRecord,
    analysis_version: str,
    repository_complete: bool,
    llm_model: str,
    db_path: Path | None,
) -> str:
    """Compute a version-sensitive fingerprint tying findings to current upstream inputs."""
    mappings = policy_repo.get_mappings_by_obligation(
        obligation.id, current_only=True, db_path=db_path
    )
    mapping_parts = [
        f"{m.id}:{m.policy_id}:{m.policy_version}:{m.mapping_version}:{m.coverage_status.value if m.coverage_status else 'None'}:{m.evidence_verification_status.value}:{m.updated_at}"
        for m in sorted(mappings, key=lambda x: x.id)
    ]
    payload = "|".join(
        [
            obligation.id,
            obligation.extraction_version or "none",
            obligation.citation_status.value,
            obligation.applicability_status.value,
            str(obligation.ambiguity_flag),
            obligation.updated_at,
            analysis_version,
            str(repository_complete),
            llm_model,
            *mapping_parts,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _persist_gap_result(
    *,
    obligation: ObligationRecord,
    result: GapAnalysisResult,
    analysis_version: str,
    idempotency_key: str,
    db_path: Path | None,
) -> FindingRecord:
    """Persist finding + multi-source evidence while preserving prior historical findings."""
    prior_current = finding_repo.get_findings_by_obligation(
        obligation.id, current_only=True, db_path=db_path
    )
    same_version_current = [
        f for f in prior_current if f.analysis_version == analysis_version
    ]
    if same_version_current:
        finding_repo.mark_findings_historical(
            obligation.id, analysis_version=analysis_version, db_path=db_path
        )

    sev = result.severity_assessment
    prio = result.priority_assessment
    unclear_flag = any(
        c.coverage_status.value == "UNCLEAR" for c in result.components
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obligation.id,
            status=result.overall_status,
            severity=sev.severity,
            severity_score=sev.severity_score,
            review_priority=prio.priority_score,
            review_priority_level=prio.priority_level,
            review_state=ReviewState.PENDING,
            analysis_summary=result.overall_explanation,
            gap_description=result.gap_description,
            rationale=f"{sev.rationale} | {prio.rationale}",
            applicability_status=obligation.applicability_status.value,
            citation_status=obligation.citation_status.value,
            evidence_status=result.evidence_status_summary,
            covered_components=result.covered_components,
            missing_requirements=result.missing_requirements,
            partial_requirements=result.partial_requirements,
            decomposed_components=[c.model_dump(mode="json") for c in result.components],
            contradictions=result.contradictions,
            uncertainties=result.uncertainties,
            severity_rationale=sev.rationale,
            priority_rationale=prio.rationale,
            ambiguity_flag=obligation.ambiguity_flag or unclear_flag or bool(result.uncertainties),
            analysis_version=analysis_version,
            is_current=True,
            idempotency_key=idempotency_key,
        ),
        db_path=db_path,
    )

    if result.evidence_records:
        ev_creates = [
            FindingEvidenceCreate(
                finding_id=finding.id,
                mapping_id=ev.mapping_id,
                evidence_type=ev.evidence_type,
                source_id=ev.source_id,
                source_reference=ev.source_reference,
                evidence_text=ev.evidence_text,
                evidence_source=ev.evidence_source,
                verification_status=ev.verification_status,
                page_number=ev.page_number,
                relevance_score=ev.relevance_score,
            )
            for ev in result.evidence_records
        ]
        finding_repo.insert_finding_evidence_bulk(ev_creates, db_path=db_path)

    return finding


def run_gap_analysis(
    document_id: str | None = None,
    obligation_ids: list[str] | None = None,
    *,
    force_reprocess: bool = False,
    repository_complete: bool = False,
    explicit_not_applicable_ids: set[str] | None = None,
    reference_date: date | None = None,
    analysis_version: str | None = None,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    settings: Settings | None = None,
) -> GapAnalysisSummary:
    """Run Stage 7 gap analysis, deterministic scoring, and evidence persistence."""
    if not document_id and not obligation_ids:
        raise ValidationError("Either document_id or obligation_ids must be provided.")

    initialize_database(db_path=db_path)
    cfg = settings or get_settings()
    eff_version = (analysis_version or cfg.gap_analysis_version).strip()
    service = llm_service or get_llm_service(cfg)
    llm_model_name = cfg.gemini_model
    na_ids = explicit_not_applicable_ids or set()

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
        raise ValidationError("No eligible obligations found for gap analysis.")

    run_ids: list[str] = []
    primary_run_id: str | None = None
    doc_for_run = document_id
    if doc_for_run is None and target_obligations:
        first_clause = clause_repo.get_clause_by_id(target_obligations[0].clause_id, db_path=db_path)
        doc_for_run = first_clause.document_id if first_clause else None

    if doc_for_run is not None:
        run_rec = doc_repo.insert_pipeline_run(
            PipelineRunCreate(
                document_id=doc_for_run,
                stage=GAP_ANALYSIS_STAGE,
                status=PipelineRunStatus.RUNNING,
            ),
            db_path=db_path,
        )
        primary_run_id = run_rec.id
        run_ids.append(primary_run_id)

    processed_cnt = 0
    skipped_cnt = 0
    created_cnt = 0
    status_counts: dict[FindingStatus, int] = {s: 0 for s in FindingStatus}
    sev_counts: dict[SeverityLevel, int] = {s: 0 for s in SeverityLevel}
    failed_list: list[GapAnalysisFailure] = []
    all_warnings: list[str] = []

    for obl in target_obligations:
        idem_key = _compute_finding_idempotency_key(
            obligation=obl,
            analysis_version=eff_version,
            repository_complete=repository_complete,
            llm_model=llm_model_name,
            db_path=db_path,
        )
        existing_current = finding_repo.get_findings_by_obligation(
            obl.id, current_only=True, db_path=db_path
        )
        matching_same_input = [
            f
            for f in existing_current
            if f.analysis_version == eff_version and f.idempotency_key == idem_key
        ]

        if matching_same_input and not force_reprocess:
            skipped_cnt += 1
            continue

        try:
            gap_result = analyze_obligation_gap(
                obl.id,
                repository_complete=repository_complete,
                explicit_not_applicable=(obl.id in na_ids),
                reference_date=reference_date,
                analysis_version=eff_version,
                db_path=db_path,
                llm_service=service,
                settings=cfg,
            )
            saved_finding = _persist_gap_result(
                obligation=obl,
                result=gap_result,
                analysis_version=eff_version,
                idempotency_key=idem_key,
                db_path=db_path,
            )
            processed_cnt += 1
            created_cnt += 1
            status_counts[saved_finding.status] = status_counts.get(saved_finding.status, 0) + 1
            sev_counts[saved_finding.severity] = sev_counts.get(saved_finding.severity, 0) + 1
            all_warnings.extend(gap_result.uncertainties)
        except Exception as exc:
            logger.exception("Gap analysis failed for obligation %s: %s", obl.id, exc)
            failed_list.append(GapAnalysisFailure(obligation_id=obl.id, error=str(exc)))

    attempted = processed_cnt + len(failed_list)
    if failed_list and processed_cnt == 0 and skipped_cnt == 0:
        final_status = PipelineRunStatus.FAILED
        err_msg = "; ".join(f"{f.obligation_id}: {f.error}" for f in failed_list)
    elif failed_list:
        final_status = PipelineRunStatus.PARTIALLY_COMPLETED
        err_msg = f"{len(failed_list)}/{max(1, attempted)} obligation gap analysis run(s) failed."
    else:
        final_status = PipelineRunStatus.COMPLETED
        err_msg = None

    metrics_payload = {
        "analysis_version": eff_version,
        "obligations_considered": len(target_obligations),
        "obligations_processed": processed_cnt,
        "obligations_skipped_existing": skipped_cnt,
        "findings_created": created_cnt,
        "compliant_count": status_counts[FindingStatus.COMPLIANT],
        "partial_count": status_counts[FindingStatus.PARTIAL],
        "non_compliant_count": status_counts[FindingStatus.NON_COMPLIANT],
        "no_policy_count": status_counts[FindingStatus.NO_POLICY],
        "manual_check_count": status_counts[FindingStatus.MANUAL_CHECK],
        "not_applicable_count": status_counts[FindingStatus.NOT_APPLICABLE],
        "critical_count": sev_counts[SeverityLevel.CRITICAL],
        "high_count": sev_counts[SeverityLevel.HIGH],
        "medium_count": sev_counts[SeverityLevel.MEDIUM],
        "low_count": sev_counts[SeverityLevel.LOW],
        "failed_analyses": [f.model_dump() for f in failed_list],
    }

    if primary_run_id is not None:
        doc_repo.update_pipeline_run_status(
            primary_run_id,
            final_status,
            records_processed=created_cnt,
            error_message=err_msg,
            details_json=json.dumps(metrics_payload),
            db_path=db_path,
        )

    return GapAnalysisSummary(
        document_id=doc_for_run,
        pipeline_run_ids=run_ids,
        status=final_status,
        analysis_version=eff_version,
        total_obligations_considered=len(target_obligations),
        obligations_processed=processed_cnt,
        obligations_skipped_existing=skipped_cnt,
        total_findings_created=created_cnt,
        compliant_count=status_counts[FindingStatus.COMPLIANT],
        partial_count=status_counts[FindingStatus.PARTIAL],
        non_compliant_count=status_counts[FindingStatus.NON_COMPLIANT],
        no_policy_count=status_counts[FindingStatus.NO_POLICY],
        manual_check_count=status_counts[FindingStatus.MANUAL_CHECK],
        not_applicable_count=status_counts[FindingStatus.NOT_APPLICABLE],
        critical_count=sev_counts[SeverityLevel.CRITICAL],
        high_count=sev_counts[SeverityLevel.HIGH],
        medium_count=sev_counts[SeverityLevel.MEDIUM],
        low_count=sev_counts[SeverityLevel.LOW],
        failed_analyses=failed_list,
        warnings=all_warnings,
    )


def get_document_gap_view_data(
    document_id: str,
    *,
    include_historical: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble persisted findings, evidence, mappings, obligations, clauses, and policies for Streamlit."""
    initialize_database(db_path=db_path)
    doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
    obligations = obligation_repo.get_obligations_by_document(document_id, db_path=db_path)
    clauses = clause_repo.get_clauses_by_document(document_id, db_path=db_path)
    mappings = policy_repo.get_mappings_by_document(document_id, current_only=True, db_path=db_path)
    policies = policy_repo.get_all_policies(active_only=False, db_path=db_path)
    findings = finding_repo.get_findings_by_document(
        document_id, current_only=not include_historical, db_path=db_path
    )

    evidence_by_finding = {
        f.id: finding_repo.get_evidence_by_finding(f.id, db_path=db_path) for f in findings
    }
    mappings_by_obligation: dict[str, list] = {}
    for m in mappings:
        mappings_by_obligation.setdefault(m.obligation_id, []).append(m)

    return {
        "document": doc,
        "obligations": {o.id: o for o in obligations},
        "clauses": {c.id: c for c in clauses},
        "mappings": mappings,
        "mappings_by_obligation": mappings_by_obligation,
        "policies": {p.id: p for p in policies},
        "findings": findings,
        "evidence_by_finding": evidence_by_finding,
    }
