"""End-to-end Stage 8 corrective action & policy amendment generation pipeline."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config.settings import Settings, get_settings
from core.actions import generate_actions_for_finding
from core.llm import LLMService, get_llm_service
from core.policy_amendment import draft_policy_amendments_for_finding
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.schemas import (
    ActionCreate,
    ActionGenerationStatus,
    FindingRecord,
    ObligationRecord,
    PipelineRunCreate,
    PipelineRunStatus,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentType,
)
from utils.exceptions import ValidationError
from utils.logger import get_logger

logger = get_logger("core.action_generation_pipeline")

ACTION_GENERATION_STAGE = "ACTION_GENERATION"


class ActionGenerationFailure(BaseModel):
    finding_id: str
    error: str


class ActionGenerationSummary(BaseModel):
    """Structured execution summary for Stage 8 action & amendment runs."""

    document_id: str | None = None
    pipeline_run_ids: list[str] = Field(default_factory=list)
    status: PipelineRunStatus
    generation_version: str
    total_findings_considered: int = 0
    findings_processed: int = 0
    findings_skipped_existing: int = 0
    findings_skipped_ineligible: int = 0
    manual_review_deferred_count: int = 0
    actions_created: int = 0
    amendments_created: int = 0
    failed_findings: list[ActionGenerationFailure] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _compute_action_idempotency_key(
    *,
    finding: FindingRecord,
    obligation: ObligationRecord,
    generation_version: str,
    repository_complete: bool,
    llm_model: str,
    internal_sla_days: int | None,
    reference_date: date | None,
    db_path: Path | None,
) -> str:
    """Compute a deterministic fingerprint tying Stage 8 drafts to upstream versions & settings."""
    mappings = policy_repo.get_mappings_by_obligation(
        obligation.id, current_only=True, db_path=db_path
    )
    mapping_parts = [
        f"{m.id}:{m.policy_version}:{m.mapping_version}:{m.evidence_verification_status.value}"
        for m in sorted(mappings, key=lambda x: x.id)
    ]
    payload = "|".join(
        [
            finding.id,
            finding.status.value,
            finding.analysis_version,
            finding.idempotency_key or "none",
            finding.updated_at,
            obligation.citation_status.value,
            obligation.deadline_type.value,
            obligation.deadline_date or "none",
            generation_version,
            str(repository_complete),
            llm_model,
            str(internal_sla_days),
            reference_date.isoformat() if reference_date else "none",
            *mapping_parts,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _should_draft_policy_amendment(
    *,
    action_creates: list[ActionCreate],
    finding: FindingRecord,
) -> bool:
    if finding.status.value in {"No Policy", "Partial", "Non-Compliant"}:
        if any(
            a.remediation_type is not None
            and a.remediation_type.value in {"Policy Update", "Documentation"}
            for a in action_creates
        ):
            return True
        # Also draft policy amendment for No Policy / missing requirements mentioning policy
        if finding.status.value == "No Policy" or any(
            "policy" in mr.lower() for mr in finding.missing_requirements
        ):
            return True
    return False


def _persist_finding_stage8_outputs(
    *,
    finding: FindingRecord,
    actions_to_create: list[ActionCreate],
    amendments_to_create: list[PolicyAmendmentDraftCreate],
    generation_version: str,
    db_path: Path | None,
) -> tuple[int, int]:
    """Persist draft actions and policy amendment drafts while preserving historical/approved records."""
    if actions_to_create:
        action_repo.mark_actions_historical(
            finding.id, generation_version=generation_version, db_path=db_path
        )
    if amendments_to_create:
        amendment_repo.mark_amendments_historical(
            finding.id, generation_version=generation_version, db_path=db_path
        )

    saved_actions = action_repo.insert_actions_bulk(actions_to_create, db_path=db_path)
    primary_action_id = saved_actions[0].id if saved_actions else None

    updated_amendments = [
        am.model_copy(update={"action_id": am.action_id or primary_action_id})
        for am in amendments_to_create
    ]
    saved_amendments = amendment_repo.insert_amendment_drafts_bulk(
        updated_amendments, db_path=db_path
    )

    return len(saved_actions), len(saved_amendments)


def run_action_generation(
    *,
    finding_ids: list[str] | None = None,
    document_id: str | None = None,
    force_regenerate: bool = False,
    repository_complete: bool = False,
    include_compliant_improvements: bool = False,
    generate_amendments: bool = True,
    reference_date: date | None = None,
    reference_event_dates: dict[str, date] | None = None,
    internal_sla_days: int | None = None,
    generation_version: str | None = None,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    settings: Settings | None = None,
) -> ActionGenerationSummary:
    """Run Stage 8 eligibility checks, corrective action generation, and policy amendment drafting."""
    if not document_id and not finding_ids:
        raise ValidationError("Either finding_ids or document_id must be provided.")

    initialize_database(db_path=db_path)
    cfg = settings or get_settings()
    eff_version = (generation_version or cfg.action_generation_version).strip()
    service = llm_service or get_llm_service(cfg)
    event_date_map = reference_event_dates or {}

    target_findings: list[FindingRecord] = []
    if document_id:
        doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
        if doc is None:
            raise ValidationError(f"Document not found: {document_id}")
        doc_findings = finding_repo.get_findings_by_document(
            document_id, current_only=True, db_path=db_path
        )
        if finding_ids is not None:
            wanted = set(finding_ids)
            target_findings = [f for f in doc_findings if f.id in wanted]
        else:
            target_findings = doc_findings
    else:
        for fid in finding_ids or []:
            f = finding_repo.get_finding_by_id(fid, db_path=db_path)
            if f is None:
                raise ValidationError(f"Finding not found: {fid}")
            target_findings.append(f)

    if not target_findings:
        raise ValidationError("No eligible findings found for Stage 8 action generation.")

    doc_for_run = document_id
    if doc_for_run is None and target_findings:
        obl = obligation_repo.get_obligation_by_id(target_findings[0].obligation_id, db_path=db_path)
        if obl is not None:
            cl = clause_repo.get_clause_by_id(obl.clause_id, db_path=db_path)
            doc_for_run = cl.document_id if cl else None

    run_ids: list[str] = []
    primary_run_id: str | None = None
    if doc_for_run is not None:
        run_rec = doc_repo.insert_pipeline_run(
            PipelineRunCreate(
                document_id=doc_for_run,
                stage=ACTION_GENERATION_STAGE,
                status=PipelineRunStatus.RUNNING,
            ),
            db_path=db_path,
        )
        primary_run_id = run_rec.id
        run_ids.append(primary_run_id)

    processed_cnt = 0
    skipped_existing_cnt = 0
    skipped_ineligible_cnt = 0
    manual_deferred_cnt = 0
    actions_created_cnt = 0
    amendments_created_cnt = 0
    failed_list: list[ActionGenerationFailure] = []
    warnings: list[str] = []

    for f in target_findings:
        obl = obligation_repo.get_obligation_by_id(f.obligation_id, db_path=db_path)
        if obl is None:
            failed_list.append(
                ActionGenerationFailure(finding_id=f.id, error=f"Missing linked obligation {f.obligation_id}")
            )
            continue

        idem_key = _compute_action_idempotency_key(
            finding=f,
            obligation=obl,
            generation_version=eff_version,
            repository_complete=repository_complete,
            llm_model=cfg.gemini_model,
            internal_sla_days=internal_sla_days if internal_sla_days is not None else cfg.internal_remediation_sla_days,
            reference_date=reference_date,
            db_path=db_path,
        )
        existing_actions = action_repo.get_actions_by_finding(
            f.id, current_only=True, db_path=db_path
        )
        matching_same = [
            a
            for a in existing_actions
            if a.generation_version == eff_version and a.idempotency_key == idem_key
        ]
        if matching_same and not force_regenerate:
            skipped_existing_cnt += 1
            continue

        try:
            ref_event_dt = event_date_map.get(obl.id) or event_date_map.get(f.id)
            action_res = generate_actions_for_finding(
                f.id,
                repository_complete=repository_complete,
                include_compliant_improvements=include_compliant_improvements,
                reference_date=reference_date,
                reference_event_date=ref_event_dt,
                internal_sla_days=internal_sla_days,
                generation_version=eff_version,
                idempotency_key=idem_key,
                db_path=db_path,
                llm_service=service,
                settings=cfg,
            )

            amendments_to_save: list[PolicyAmendmentDraftCreate] = []
            if action_res.generation_status in {
                ActionGenerationStatus.SKIPPED_COMPLIANT,
                ActionGenerationStatus.SKIPPED_NOT_APPLICABLE,
            }:
                skipped_ineligible_cnt += 1
                warnings.append(action_res.generation_summary)
                continue

            if action_res.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED:
                manual_deferred_cnt += 1
                if generate_amendments:
                    am_res = draft_policy_amendments_for_finding(
                        f.id,
                        repository_complete=repository_complete,
                        generation_version=eff_version,
                        idempotency_key=idem_key,
                        db_path=db_path,
                        llm_service=service,
                        settings=cfg,
                    )
                    amendments_to_save = am_res.amendments
            elif generate_amendments and _should_draft_policy_amendment(
                action_creates=action_res.actions,
                finding=f,
            ):
                am_res = draft_policy_amendments_for_finding(
                    f.id,
                    repository_complete=repository_complete,
                    generation_version=eff_version,
                    idempotency_key=idem_key,
                    db_path=db_path,
                    llm_service=service,
                    settings=cfg,
                )
                amendments_to_save = [
                    d
                    for d in am_res.amendments
                    if d.amendment_type != PolicyAmendmentType.NO_AMENDMENT_REQUIRED
                ]

            if action_res.due_date_recommendation.warning:
                warnings.append(f"Finding {f.id}: {action_res.due_date_recommendation.warning}")

            n_act, n_am = _persist_finding_stage8_outputs(
                finding=f,
                actions_to_create=action_res.actions,
                amendments_to_create=amendments_to_save,
                generation_version=eff_version,
                db_path=db_path,
            )
            processed_cnt += 1
            actions_created_cnt += n_act
            amendments_created_cnt += n_am
        except Exception as exc:
            logger.exception("Stage 8 generation failed for finding %s: %s", f.id, exc)
            failed_list.append(ActionGenerationFailure(finding_id=f.id, error=str(exc)))

    attempted = processed_cnt + len(failed_list)
    if failed_list and processed_cnt == 0 and skipped_existing_cnt == 0 and skipped_ineligible_cnt == 0:
        final_status = PipelineRunStatus.FAILED
        err_msg = "; ".join(f"{fl.finding_id}: {fl.error}" for fl in failed_list)
    elif failed_list:
        final_status = PipelineRunStatus.PARTIALLY_COMPLETED
        err_msg = f"{len(failed_list)}/{max(1, attempted)} finding action generation(s) failed."
    else:
        final_status = PipelineRunStatus.COMPLETED
        err_msg = None

    details_payload = {
        "generation_version": eff_version,
        "findings_considered": len(target_findings),
        "findings_processed": processed_cnt,
        "findings_skipped_existing": skipped_existing_cnt,
        "findings_skipped_ineligible": skipped_ineligible_cnt,
        "manual_review_deferred": manual_deferred_cnt,
        "actions_created": actions_created_cnt,
        "amendments_created": amendments_created_cnt,
        "failed_findings": [fl.model_dump() for fl in failed_list],
    }

    if primary_run_id is not None:
        doc_repo.update_pipeline_run_status(
            primary_run_id,
            final_status,
            records_processed=actions_created_cnt + amendments_created_cnt,
            error_message=err_msg,
            details_json=json.dumps(details_payload),
            db_path=db_path,
        )

    return ActionGenerationSummary(
        document_id=doc_for_run,
        pipeline_run_ids=run_ids,
        status=final_status,
        generation_version=eff_version,
        total_findings_considered=len(target_findings),
        findings_processed=processed_cnt,
        findings_skipped_existing=skipped_existing_cnt,
        findings_skipped_ineligible=skipped_ineligible_cnt,
        manual_review_deferred_count=manual_deferred_cnt,
        actions_created=actions_created_cnt,
        amendments_created=amendments_created_cnt,
        failed_findings=failed_list,
        warnings=warnings,
    )


def get_document_action_view_data(
    document_id: str,
    *,
    include_historical: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble persisted findings, draft actions, amendment drafts, policies, and obligations for UI."""
    initialize_database(db_path=db_path)
    doc = doc_repo.get_document_by_id(document_id, db_path=db_path)
    obligations = obligation_repo.get_obligations_by_document(document_id, db_path=db_path)
    clauses = clause_repo.get_clauses_by_document(document_id, db_path=db_path)
    findings = finding_repo.get_findings_by_document(
        document_id, current_only=True, db_path=db_path
    )
    actions = action_repo.get_actions_by_document(
        document_id, current_only=not include_historical, db_path=db_path
    )
    amendments = amendment_repo.get_amendments_by_document(
        document_id, current_only=not include_historical, db_path=db_path
    )
    policies = policy_repo.get_all_policies(active_only=False, db_path=db_path)

    return {
        "document": doc,
        "obligations": {o.id: o for o in obligations},
        "clauses": {c.id: c for c in clauses},
        "findings": findings,
        "findings_by_id": {f.id: f for f in findings},
        "actions": actions,
        "amendments": amendments,
        "policies": {p.id: p for p in policies},
    }
