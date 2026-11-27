"""Policy amendment drafting grounded in regulatory obligations and internal policies (Stage 8)."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from ai.models import PolicyAmendmentResponse
from ai.prompt_manager import PromptManager
from config.settings import Settings, get_settings
from core.actions import check_action_eligibility
from core.llm import LLMService, get_llm_service
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    AmendmentGenerationStatus,
    PolicyAmendmentDraftCreate,
    PolicyAmendmentType,
    PolicyRecord,
)
from utils.exceptions import LLMNotConfiguredError, LLMProviderError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.policy_amendment")

_NON_DRAFT_AMENDMENT_TYPES = {
    PolicyAmendmentType.NO_AMENDMENT_REQUIRED,
    PolicyAmendmentType.MANUAL_REVIEW_REQUIRED,
}


class PolicyAmendmentResult(BaseModel):
    """Structured Stage 8 output for policy amendment drafting on a finding."""

    finding_id: str
    obligation_id: str
    generation_status: AmendmentGenerationStatus
    amendments: list[PolicyAmendmentDraftCreate] = Field(default_factory=list)
    generation_summary: str
    llm_used: bool = False
    llm_cached: bool = False


def _format_policy_context(
    mapped_policies: list[PolicyRecord],
    mappings_by_policy: dict[str, list],
) -> str:
    if not mapped_policies:
        return "No existing internal policy mapped (draft must be flagged NEW_POLICY_SECTION if applicable)."

    blocks: list[str] = []
    for pol in mapped_policies:
        related_maps = mappings_by_policy.get(pol.id, [])
        quotes = [m.evidence_quote for m in related_maps if m.evidence_quote]
        sections = [m.section_reference for m in related_maps if m.section_reference]
        excerpt = "\n  ".join(quotes) if quotes else pol.text.strip()[:1200]
        blocks.append(
            f"[Policy ID: {pol.id} | Title: {pol.title or pol.source} | Version: v{pol.version_number} | "
            f"Type: {pol.source_type.value} | Sections: {', '.join(sections) or pol.section or 'N/A'}]\n"
            f"Existing Policy Excerpt:\n  {excerpt}"
        )
    return "\n\n---\n\n".join(blocks)


def draft_policy_amendments_for_finding(
    finding_id: str,
    *,
    action_id: str | None = None,
    repository_complete: bool = False,
    generation_version: str | None = None,
    idempotency_key: str | None = None,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    prompt_manager: PromptManager | None = None,
    settings: Settings | None = None,
) -> PolicyAmendmentResult:
    """Draft evidence-grounded policy amendments for human review without modifying source policies."""
    if not finding_id or not finding_id.strip():
        raise ValidationError("finding_id must not be empty.")

    initialize_database(db_path=db_path)
    cfg = settings or get_settings()
    eff_version = (generation_version or cfg.action_generation_version).strip()

    finding = finding_repo.get_finding_by_id(finding_id, db_path=db_path)
    if finding is None:
        raise ValidationError(f"Finding not found: {finding_id}")

    obligation = obligation_repo.get_obligation_by_id(finding.obligation_id, db_path=db_path)
    if obligation is None:
        raise ValidationError(f"Linked obligation not found: {finding.obligation_id}")

    mappings = policy_repo.get_mappings_by_obligation(
        obligation.id, current_only=True, db_path=db_path
    )
    all_policies = policy_repo.get_all_policies(active_only=False, db_path=db_path)
    policies_by_id = {p.id: p for p in all_policies}
    mapped_policies: list[PolicyRecord] = []
    seen_pids: set[str] = set()
    mappings_by_policy: dict[str, list] = {}
    for m in mappings:
        mappings_by_policy.setdefault(m.policy_id, []).append(m)
        if m.policy_id in policies_by_id and m.policy_id not in seen_pids:
            seen_pids.add(m.policy_id)
            mapped_policies.append(policies_by_id[m.policy_id])

    eligibility = check_action_eligibility(
        finding,
        obligation,
        mappings,
        repository_complete=repository_complete,
        db_path=db_path,
    )

    clause = clause_repo.get_clause_by_id(obligation.clause_id, db_path=db_path)
    document = doc_repo.get_document_by_id(clause.document_id, db_path=db_path) if clause else None
    reg_ref = (
        f"{document.title if document else 'Unknown Document'} "
        f"({document.authority.value if document else 'Unknown'}) | "
        f"Clause {clause.clause_number if clause and clause.clause_number else 'Unnumbered'}"
    )

    if not eligibility.eligible:
        reason_str = "; ".join(eligibility.reasons)
        if eligibility.generation_status.value == "Manual Review Required":
            draft = PolicyAmendmentDraftCreate(
                finding_id=finding.id,
                action_id=action_id,
                target_policy_id=mapped_policies[0].id if mapped_policies else None,
                amendment_title="Policy Amendment Deferred Pending Manual Review",
                amendment_type=PolicyAmendmentType.MANUAL_REVIEW_REQUIRED,
                target_section=mappings[0].section_reference if mappings else None,
                existing_wording=mappings[0].evidence_quote if mappings else None,
                proposed_wording=None,
                amendment_rationale=f"Policy amendment drafting deferred: {reason_str}",
                regulatory_reference=reg_ref,
                evidence_references=[obligation.id, *[m.policy_id for m in mappings]],
                assumptions=eligibility.missing_information,
                review_notes="Resolve citation, applicability, or evidence verification issues before drafting policy text.",
                generation_status=AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED,
                generation_version=eff_version,
                idempotency_key=idempotency_key,
            )
            return PolicyAmendmentResult(
                finding_id=finding.id,
                obligation_id=obligation.id,
                generation_status=AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED,
                amendments=[draft],
                generation_summary=f"Manual review required before drafting policy wording: {reason_str}",
                llm_used=False,
            )

        return PolicyAmendmentResult(
            finding_id=finding.id,
            obligation_id=obligation.id,
            generation_status=AmendmentGenerationStatus.NO_AMENDMENT_REQUIRED,
            amendments=[],
            generation_summary=f"No policy amendment required ({eligibility.generation_status.value}).",
            llm_used=False,
        )

    service = llm_service or get_llm_service(cfg)
    if not service.get_health_status().available:
        raise LLMNotConfiguredError(
            service.get_health_status().status_message
            or "Gemini LLM service is unavailable; policy amendment drafting cannot proceed."
        )

    allowed_policy_ids = {p.id for p in mapped_policies}
    allowed_evidence_ids = {obligation.id} | allowed_policy_ids | {m.id for m in mappings}

    pm = prompt_manager or PromptManager()
    prompt = pm.render_prompt(
        "policy_amendment.txt",
        {
            "generation_version": eff_version,
            "analysis_version": finding.analysis_version,
            "finding_id": finding.id,
            "obligation_id": obligation.id,
            "regulatory_reference": reg_ref,
            "requirement": obligation.requirement,
            "source_quote": obligation.source_quote,
            "gap_description": finding.gap_description or finding.analysis_summary or "Gap requires policy alignment.",
            "missing_requirements": finding.missing_requirements,
            "contradictions": finding.contradictions,
            "allowed_policy_ids": sorted(allowed_policy_ids),
            "allowed_evidence_ids": sorted(allowed_evidence_ids),
            "policy_context": _format_policy_context(mapped_policies, mappings_by_policy),
        },
    )

    llm_resp = service.generate_structured(prompt, PolicyAmendmentResponse)
    if not llm_resp.success or llm_resp.parsed_data is None:
        err_msg = llm_resp.error or "; ".join(llm_resp.validation_errors) or "LLM policy amendment drafting failed."
        raise LLMProviderError(err_msg)

    parsed = llm_resp.parsed_data
    created: list[PolicyAmendmentDraftCreate] = []
    for item in parsed.amendments:
        target_pid = item.target_policy_id.strip() if item.target_policy_id else None
        if target_pid is not None and target_pid not in allowed_policy_ids:
            raise ValidationError(
                f"Policy amendment '{item.amendment_title}' references unknown target_policy_id '{target_pid}'."
            )
        unknown_refs = [ref for ref in item.evidence_references if ref not in allowed_evidence_ids]
        if unknown_refs:
            raise ValidationError(
                f"Policy amendment '{item.amendment_title}' references unknown evidence ID(s): {unknown_refs}."
            )

        status = item.generation_status
        if item.amendment_type == PolicyAmendmentType.NO_AMENDMENT_REQUIRED:
            status = AmendmentGenerationStatus.NO_AMENDMENT_REQUIRED
        elif item.amendment_type == PolicyAmendmentType.MANUAL_REVIEW_REQUIRED:
            status = AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED

        existing_wording = item.existing_wording
        if item.amendment_type == PolicyAmendmentType.NEW_POLICY_SECTION:
            target_pid = None
            existing_wording = None

        created.append(
            PolicyAmendmentDraftCreate(
                finding_id=finding.id,
                action_id=action_id,
                target_policy_id=target_pid,
                amendment_title=item.amendment_title,
                amendment_type=item.amendment_type,
                target_section=item.target_section,
                existing_wording=existing_wording,
                proposed_wording=item.proposed_wording,
                amendment_rationale=item.amendment_rationale,
                regulatory_reference=item.regulatory_reference or reg_ref,
                evidence_references=item.evidence_references or [obligation.id],
                assumptions=item.assumptions,
                review_notes=item.review_notes,
                generation_status=status,
                generation_version=eff_version,
                is_current=True,
                idempotency_key=idempotency_key,
            )
        )

    if not created:
        overall_status = AmendmentGenerationStatus.NO_AMENDMENT_REQUIRED
    elif all(d.amendment_type == PolicyAmendmentType.MANUAL_REVIEW_REQUIRED for d in created):
        overall_status = AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED
    elif all(d.amendment_type in _NON_DRAFT_AMENDMENT_TYPES for d in created):
        overall_status = AmendmentGenerationStatus.NO_AMENDMENT_REQUIRED
    else:
        overall_status = AmendmentGenerationStatus.DRAFT

    return PolicyAmendmentResult(
        finding_id=finding.id,
        obligation_id=obligation.id,
        generation_status=overall_status,
        amendments=created,
        generation_summary=parsed.generation_summary,
        llm_used=True,
        llm_cached=llm_resp.cached,
    )
