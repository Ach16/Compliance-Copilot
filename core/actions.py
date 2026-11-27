"""Corrective action generation, eligibility, deterministic due-date logic, and validation (Stage 8)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.models import ActionGenerationResponse, CorrectiveActionSuggestion
from ai.prompt_manager import PromptManager
from config.settings import Settings, get_settings
from core.compliance_references import resolve_department_and_owner
from core.llm import LLMService, get_llm_service
from database.db import database_connection, initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ActionCreate,
    ActionGenerationStatus,
    ActionStatus,
    ApplicabilityStatus,
    CitationStatus,
    DeadlineType,
    EvidenceVerificationStatus,
    FindingRecord,
    FindingStatus,
    ObligationPolicyMappingRecord,
    ObligationRecord,
    OrganizationRecord,
    PolicyRecord,
)
from utils.exceptions import LLMNotConfiguredError, LLMProviderError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.actions")

OWNER_ROLE_TO_BE_CONFIRMED = "OWNER_ROLE_TO_BE_CONFIRMED"
_RELATIVE_DAYS_RE = re.compile(r"\bwithin\s+(\d+)\s+days?\b", re.IGNORECASE)
_PERSON_TITLE_RE = re.compile(
    r"^(?:Mr|Ms|Mrs|Dr|Prof)\.\s+|^[A-Z][a-z]+\s+[A-Z][a-z]+$",
)
_KNOWN_ROLE_KEYWORDS = (
    "officer",
    "manager",
    "lead",
    "head",
    "ciso",
    "cto",
    "cro",
    "cco",
    "dpo",
    "legal",
    "compliance",
    "security",
    "risk",
    "audit",
    "governance",
    "operations",
    "owner",
    "committee",
    "team",
    "board",
    "function",
    "department",
    "admin",
)


class ActionEligibilityResult(BaseModel):
    """Outcome of Stage 8 eligibility screening prior to calling Gemini."""

    eligible: bool
    generation_status: ActionGenerationStatus
    reasons: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    is_optional_improvement: bool = False


class DueDateRecommendation(BaseModel):
    """Deterministic, evidence-grounded due-date calculation."""

    regulatory_deadline: str | None = None
    suggested_due_date: str | None = None
    due_date_basis: str
    is_overdue: bool = False
    warning: str | None = None


class ActionPlanGenerationResult(BaseModel):
    """Complete validated Stage 8 corrective action generation output for one finding."""

    finding_id: str
    obligation_id: str
    generation_status: ActionGenerationStatus
    actions: list[ActionCreate] = Field(default_factory=list)
    manual_review_reason: str | None = None
    missing_information: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    generation_summary: str
    due_date_recommendation: DueDateRecommendation
    llm_used: bool = False
    llm_cached: bool = False


def _load_organization_profile(db_path: Path | None) -> OrganizationRecord | None:
    with database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM organizations ORDER BY created_at DESC LIMIT 1;"
        ).fetchone()
    return OrganizationRecord.model_validate(dict(row)) if row else None


def check_action_eligibility(
    finding: FindingRecord,
    obligation: ObligationRecord,
    mappings: list[ObligationPolicyMappingRecord],
    *,
    repository_complete: bool = False,
    include_compliant_improvements: bool = False,
    db_path: Path | None = None,
) -> ActionEligibilityResult:
    """Enforce strict Stage 8 eligibility rules before invoking Gemini."""
    if finding.status == FindingStatus.NOT_APPLICABLE:
        return ActionEligibilityResult(
            eligible=False,
            generation_status=ActionGenerationStatus.SKIPPED_NOT_APPLICABLE,
            reasons=["Obligation is explicitly Not Applicable; no remediation action is required."],
        )

    if finding.status == FindingStatus.COMPLIANT:
        if include_compliant_improvements:
            return ActionEligibilityResult(
                eligible=True,
                generation_status=ActionGenerationStatus.DRAFT,
                reasons=[
                    "Optional non-mandatory improvement mode enabled for Compliant finding; "
                    "not a compliance gap."
                ],
                is_optional_improvement=True,
            )
        return ActionEligibilityResult(
            eligible=False,
            generation_status=ActionGenerationStatus.SKIPPED_COMPLIANT,
            reasons=["Finding status is Compliant; no mandatory corrective action required."],
        )

    manual_reasons: list[str] = []
    missing_info: list[str] = []

    if finding.status == FindingStatus.MANUAL_CHECK:
        manual_reasons.append("Finding status is Manual Check pending underlying resolution.")
        if finding.uncertainties:
            missing_info.extend(finding.uncertainties)

    if obligation.citation_status in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        manual_reasons.append(
            f"Regulatory citation verification status is '{obligation.citation_status.value}'."
        )
        missing_info.append("Verified verbatim regulatory citation in source PDF.")

    if obligation.applicability_status == ApplicabilityStatus.UNKNOWN:
        manual_reasons.append("Regulatory applicability scope is UNKNOWN.")
        missing_info.append("Confirmed applicability assessment for the entity.")

    if finding.ambiguity_flag:
        missing_info.append("Underlying obligation/finding flagged ambiguous — verify regulatory interpretation during human review.")

    if any(
        m.evidence_verification_status == EvidenceVerificationStatus.UNVERIFIED
        for m in mappings
    ):
        manual_reasons.append("One or more mapped internal policy quotations are UNVERIFIED.")
        missing_info.append("Verified exact policy quotation or source section excerpt.")

    if finding.contradictions:
        manual_reasons.append("Conflicting policy/control evidence exists and requires verification.")
        missing_info.append("Resolution of conflicting internal policy/control statements.")

    if finding.status == FindingStatus.NO_POLICY:
        active_policies = policy_repo.get_all_policies(active_only=True, db_path=db_path)
        if not repository_complete and not active_policies:
            manual_reasons.append(
                "Policy repository is empty and repository completeness is not established."
            )
            missing_info.append("Confirmation of complete internal policy repository or uploaded policies.")
        elif not repository_complete and not mappings:
            manual_reasons.append(
                "No policy mapping exists and repository completeness is not confirmed (repository_complete=True required)."
            )
            missing_info.append("Confirmation that all applicable internal policies have been indexed.")

    if manual_reasons:
        return ActionEligibilityResult(
            eligible=False,
            generation_status=ActionGenerationStatus.MANUAL_REVIEW_REQUIRED,
            reasons=manual_reasons,
            missing_information=missing_info,
        )

    if finding.status in {FindingStatus.NON_COMPLIANT, FindingStatus.PARTIAL, FindingStatus.NO_POLICY}:
        return ActionEligibilityResult(
            eligible=True,
            generation_status=ActionGenerationStatus.DRAFT,
            reasons=[f"Finding status '{finding.status.value}' is eligible for draft remediation."],
        )

    return ActionEligibilityResult(
        eligible=False,
        generation_status=ActionGenerationStatus.MANUAL_REVIEW_REQUIRED,
        reasons=[f"Unsupported finding state '{finding.status.value}' requires manual review."],
        missing_information=["Clarified finding state."],
    )


def calculate_action_due_date(
    obligation: ObligationRecord,
    *,
    reference_date: date | None = None,
    reference_event_date: date | None = None,
    internal_sla_days: int | None = None,
    settings: Settings | None = None,
) -> DueDateRecommendation:
    """Deterministically calculate due-date recommendation without fabricating regulatory dates."""
    cfg = settings or get_settings()
    eff_sla = (
        internal_sla_days
        if internal_sla_days is not None
        else cfg.internal_remediation_sla_days
    )

    if obligation.deadline_type == DeadlineType.FIXED_DATE:
        raw_due = (obligation.deadline_date or "").strip()
        if not raw_due:
            return DueDateRecommendation(
                regulatory_deadline=None,
                suggested_due_date=None,
                due_date_basis="INVALID_OR_MISSING_FIXED_DATE: FIXED_DATE obligation lacks ISO calendar date.",
                warning="Explicit deadline date is missing.",
            )
        try:
            parsed_due = date.fromisoformat(raw_due)
        except ValueError:
            return DueDateRecommendation(
                regulatory_deadline=None,
                suggested_due_date=None,
                due_date_basis=f"INVALID_FIXED_DATE: Could not parse '{raw_due}' as YYYY-MM-DD.",
                warning=f"Unparseable regulatory date '{raw_due}'.",
            )

        reg_iso = parsed_due.isoformat()
        if reference_date is None:
            return DueDateRecommendation(
                regulatory_deadline=reg_iso,
                suggested_due_date=reg_iso,
                due_date_basis=(
                    f"FIXED_REGULATORY_DEADLINE: Set to verified regulatory deadline {reg_iso} "
                    "(reference date not supplied for overdue verification)."
                ),
                warning="Reference date not provided to evaluate whether fixed deadline has passed.",
            )

        if parsed_due < reference_date:
            return DueDateRecommendation(
                regulatory_deadline=reg_iso,
                suggested_due_date=None,
                is_overdue=True,
                due_date_basis=(
                    f"OVERDUE_REGULATORY_DEADLINE: Verified regulatory deadline {reg_iso} "
                    f"is overdue relative to {reference_date.isoformat()}; not extended automatically."
                ),
                warning=f"Regulatory deadline {reg_iso} is overdue.",
            )

        if eff_sla is not None:
            sla_date = reference_date + timedelta(days=eff_sla)
            if sla_date < parsed_due:
                return DueDateRecommendation(
                    regulatory_deadline=reg_iso,
                    suggested_due_date=sla_date.isoformat(),
                    due_date_basis=(
                        f"INTERNAL_SLA_WITHIN_FIXED_DEADLINE: Internal SLA ({eff_sla}d -> "
                        f"{sla_date.isoformat()}) precedes regulatory deadline {reg_iso}."
                    ),
                )
        return DueDateRecommendation(
            regulatory_deadline=reg_iso,
            suggested_due_date=reg_iso,
            due_date_basis=f"FIXED_REGULATORY_DEADLINE: Matches verified regulatory deadline {reg_iso}.",
        )

    if obligation.deadline_type == DeadlineType.RELATIVE:
        if reference_event_date is None:
            return DueDateRecommendation(
                regulatory_deadline=None,
                suggested_due_date=None,
                due_date_basis=(
                    "REFERENCE_EVENT_REQUIRED: Relative regulatory deadline "
                    f"('{obligation.deadline_text or 'unspecified trigger'}') cannot be converted "
                    "to a calendar date without a verified reference event date."
                ),
                warning="Missing verified trigger/reference event date for relative deadline.",
            )

        match = _RELATIVE_DAYS_RE.search(obligation.deadline_text or "")
        if not match:
            return DueDateRecommendation(
                regulatory_deadline=None,
                suggested_due_date=None,
                due_date_basis=(
                    "REFERENCE_EVENT_REQUIRED: Relative deadline wording "
                    f"('{obligation.deadline_text or ''}') requires manual calendar calculation."
                ),
                warning="Relative deadline expression could not be safely converted in days.",
            )
        days_offset = int(match.group(1))
        derived = (reference_event_date + timedelta(days=days_offset)).isoformat()
        return DueDateRecommendation(
            regulatory_deadline=derived,
            suggested_due_date=derived,
            due_date_basis=(
                f"RELATIVE_DEADLINE_VERIFIED_EVENT: Computed {days_offset} day(s) from verified "
                f"reference event date {reference_event_date.isoformat()}."
            ),
        )

    # No explicit regulatory deadline (NOT_SPECIFIED or ONGOING)
    if eff_sla is not None and reference_date is not None:
        sla_iso = (reference_date + timedelta(days=eff_sla)).isoformat()
        return DueDateRecommendation(
            regulatory_deadline=None,
            suggested_due_date=sla_iso,
            due_date_basis=(
                f"INTERNAL_TARGET_SLA: No explicit regulatory deadline; derived {sla_iso} from "
                f"configured internal SLA of {eff_sla} day(s)."
            ),
        )

    return DueDateRecommendation(
        regulatory_deadline=None,
        suggested_due_date=None,
        due_date_basis=(
            "NO_EXPLICIT_REGULATORY_DEADLINE: Obligation contains no explicit calendar deadline "
            "and no internal SLA target is configured."
        ),
    )


def _looks_like_person_name(value: str) -> bool:
    cleaned = value.strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    if any(k in low for k in _KNOWN_ROLE_KEYWORDS):
        return False
    return bool(_PERSON_TITLE_RE.match(cleaned))


def resolve_owner_recommendation(
    *,
    suggested_department: str | None,
    suggested_role: str | None,
    obligation: ObligationRecord,
    mapped_policies: list[PolicyRecord],
) -> tuple[str | None, str]:
    """Normalize suggested department and functional owner role (never personal names)."""
    dept = (suggested_department or "").strip() or None
    if not dept:
        for pol in mapped_policies:
            if pol.department and pol.department.strip():
                dept = pol.department.strip()
                break

    role_candidates = [
        (suggested_role or "").strip(),
        (obligation.responsible_function or "").strip(),
        *[pol.owner_role.strip() for pol in mapped_policies if pol.owner_role and pol.owner_role.strip()],
    ]
    chosen_role = OWNER_ROLE_TO_BE_CONFIRMED
    for cand in role_candidates:
        if not cand:
            continue
        if cand.upper() == OWNER_ROLE_TO_BE_CONFIRMED:
            continue
        if _looks_like_person_name(cand):
            logger.warning("Rejected personal name '%s' as owner_role suggestion.", cand)
            continue
        chosen_role = cand
        break

    if not dept or chosen_role == OWNER_ROLE_TO_BE_CONFIRMED:
        ref_dept, ref_role = resolve_department_and_owner(
            suggested_department,
            suggested_role,
            obligation.responsible_function,
            obligation.requirement,
            *(pol.title or pol.source for pol in mapped_policies),
        )
        if not dept and ref_dept:
            dept = ref_dept
        if chosen_role == OWNER_ROLE_TO_BE_CONFIRMED and ref_role:
            chosen_role = ref_role

    return dept, chosen_role


def validate_action_suggestion(
    suggestion: CorrectiveActionSuggestion,
    *,
    allowed_obligation_ids: set[str],
    allowed_policy_ids: set[str],
) -> None:
    """Validate that an AI action references only real supplied DB IDs."""
    unknown_obls = [oid for oid in suggestion.source_obligation_ids if oid not in allowed_obligation_ids]
    if unknown_obls:
        raise ValidationError(
            f"Generated action '{suggestion.action_title}' references unknown obligation ID(s): {unknown_obls}."
        )
    unknown_pols = [pid for pid in suggestion.source_policy_ids if pid not in allowed_policy_ids]
    if unknown_pols:
        raise ValidationError(
            f"Generated action '{suggestion.action_title}' references unknown policy ID(s): {unknown_pols}."
        )


def _format_evidence_context(
    finding: FindingRecord,
    mappings: list[ObligationPolicyMappingRecord],
    policies_by_id: dict[str, PolicyRecord],
    db_path: Path | None,
) -> str:
    ev_rows = finding_repo.get_evidence_by_finding(finding.id, db_path=db_path)
    lines: list[str] = []
    for m in mappings:
        pol = policies_by_id.get(m.policy_id)
        title = (pol.title or pol.source) if pol else m.policy_id
        lines.append(
            f"- Policy ID: {m.policy_id} | Title: {title} (v{m.policy_version}, "
            f"Dept: {pol.department if pol else 'N/A'}, Role: {pol.owner_role if pol else 'N/A'}) | "
            f"Section: {m.section_reference or 'N/A'} | Coverage: {m.coverage_status.value if m.coverage_status else 'N/A'} | "
            f"Verification: {m.evidence_verification_status.value}\n  Quote: {m.evidence_quote or 'None'}"
        )
    for ev in ev_rows:
        lines.append(
            f"- Finding Evidence ({ev.evidence_type.value}): source={ev.source_reference or ev.evidence_source} | "
            f"verification={ev.verification_status or 'N/A'} | page={ev.page_number or 'N/A'}\n  Text: {ev.evidence_text[:600]}"
        )
    return "\n".join(lines) if lines else "No mapped internal policy/control records available."


def generate_actions_for_finding(
    finding_id: str,
    *,
    repository_complete: bool = False,
    include_compliant_improvements: bool = False,
    reference_date: date | None = None,
    reference_event_date: date | None = None,
    internal_sla_days: int | None = None,
    generation_version: str | None = None,
    idempotency_key: str | None = None,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    prompt_manager: PromptManager | None = None,
    settings: Settings | None = None,
) -> ActionPlanGenerationResult:
    """Generate validated draft corrective actions for a Stage 7 finding (never auto-approved)."""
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
    mapped_policies = [policies_by_id[m.policy_id] for m in mappings if m.policy_id in policies_by_id]

    eligibility = check_action_eligibility(
        finding,
        obligation,
        mappings,
        repository_complete=repository_complete,
        include_compliant_improvements=include_compliant_improvements,
        db_path=db_path,
    )
    due_rec = calculate_action_due_date(
        obligation,
        reference_date=reference_date,
        reference_event_date=reference_event_date,
        internal_sla_days=internal_sla_days,
        settings=cfg,
    )

    if not eligibility.eligible:
        reason_str = "; ".join(eligibility.reasons)
        summary_text = (
            f"Action generation did not run LLM remediation ({eligibility.generation_status.value}): "
            f"{reason_str}"
        )
        placeholder_action: list[ActionCreate] = []
        if eligibility.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED:
            ph_dept, ph_role = resolve_owner_recommendation(
                suggested_department=mapped_policies[0].department if mapped_policies else None,
                suggested_role=obligation.responsible_function,
                obligation=obligation,
                mapped_policies=mapped_policies,
            )
            placeholder_action = [
                ActionCreate(
                    finding_id=finding.id,
                    action_title="Manual Compliance Review Required Before Remediation",
                    action_description=(
                        f"Remediation action generation deferred for manual review: {reason_str}"
                    ),
                    action_reason="Underlying finding contains unverified citations, uncertain applicability, or incomplete evidence.",
                    department=ph_dept,
                    owner_role=ph_role,
                    assigned_owner=None,
                    priority=finding.review_priority_level.value,
                    regulatory_deadline=due_rec.regulatory_deadline,
                    suggested_due_date=None,
                    due_date_basis=due_rec.due_date_basis,
                    verification_criteria="Compliance officer resolves missing/unverified evidence and re-runs analysis.",
                    source_obligation_ids=[obligation.id],
                    source_policy_ids=[m.policy_id for m in mappings],
                    action_status=ActionStatus.DRAFT,
                    generation_status=ActionGenerationStatus.MANUAL_REVIEW_REQUIRED,
                    manual_review_reason=reason_str,
                    generation_summary=summary_text,
                    assumptions=eligibility.missing_information,
                    generation_version=eff_version,
                    idempotency_key=idempotency_key,
                )
            ]
        return ActionPlanGenerationResult(
            finding_id=finding.id,
            obligation_id=obligation.id,
            generation_status=eligibility.generation_status,
            actions=placeholder_action,
            manual_review_reason=reason_str if eligibility.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED else None,
            missing_information=eligibility.missing_information,
            assumptions=eligibility.missing_information,
            generation_summary=summary_text,
            due_date_recommendation=due_rec,
            llm_used=False,
        )

    service = llm_service or get_llm_service(cfg)
    if not service.get_health_status().available:
        raise LLMNotConfiguredError(
            service.get_health_status().status_message
            or "Gemini LLM service is unavailable; action generation cannot proceed."
        )

    clause = clause_repo.get_clause_by_id(obligation.clause_id, db_path=db_path)
    document = doc_repo.get_document_by_id(clause.document_id, db_path=db_path) if clause else None
    org = _load_organization_profile(db_path)
    org_text = (
        f"Name: {org.name} | Entity Type: {org.entity_type.value} | Industry: {org.industry or 'N/A'} | "
        f"Jurisdictions: {', '.join(org.regulatory_jurisdictions)}"
        if org
        else "No organization profile configured."
    )

    allowed_obligation_ids = {obligation.id}
    allowed_policy_ids = {m.policy_id for m in mappings} | {p.id for p in mapped_policies}
    mapping_ver = ",".join(sorted({m.mapping_version for m in mappings})) or "none"

    pm = prompt_manager or PromptManager()
    prompt = pm.render_prompt(
        "action_generation.txt",
        {
            "generation_version": eff_version,
            "analysis_version": finding.analysis_version,
            "mapping_version": mapping_ver,
            "finding_id": finding.id,
            "allowed_obligation_ids": sorted(allowed_obligation_ids),
            "allowed_policy_ids": sorted(allowed_policy_ids),
            "organization_context": org_text,
            "obligation_id": obligation.id,
            "source_reference": f"{document.title if document else 'Unknown'} ({document.authority.value if document else 'Unknown'}) | Clause {clause.clause_number if clause else 'Unnumbered'}",
            "obligation_type": obligation.obligation_type.value,
            "requirement": obligation.requirement,
            "regulatory_action": obligation.regulatory_action or "Not specified",
            "responsible_function": obligation.responsible_function or "Not specified",
            "deadline_text": obligation.deadline_text or "Not specified",
            "deadline_date": obligation.deadline_date or "N/A",
            "deadline_type": obligation.deadline_type.value,
            "citation_status": obligation.citation_status.value,
            "source_quote": obligation.source_quote,
            "finding_status": finding.status.value,
            "severity": finding.severity.value,
            "severity_score": finding.severity_score if finding.severity_score is not None else 0,
            "review_priority_level": finding.review_priority_level.value,
            "review_priority_score": finding.review_priority,
            "gap_description": finding.gap_description or finding.analysis_summary or "Not specified",
            "missing_requirements": finding.missing_requirements,
            "partial_requirements": finding.partial_requirements,
            "covered_components": finding.covered_components,
            "contradictions": finding.contradictions,
            "evidence_context": _format_evidence_context(finding, mappings, policies_by_id, db_path),
        },
    )

    llm_resp = service.generate_structured(prompt, ActionGenerationResponse)
    if not llm_resp.success or llm_resp.parsed_data is None:
        err_msg = llm_resp.error or "; ".join(llm_resp.validation_errors) or "LLM action generation failed."
        raise LLMProviderError(err_msg)

    parsed = llm_resp.parsed_data
    if not parsed.actions:
        raise ValidationError("Gemini returned no corrective actions for an eligible gap finding.")

    created_actions: list[ActionCreate] = []
    for sug in parsed.actions:
        validate_action_suggestion(
            sug,
            allowed_obligation_ids=allowed_obligation_ids,
            allowed_policy_ids=allowed_policy_ids,
        )
        dept, owner_role = resolve_owner_recommendation(
            suggested_department=sug.department,
            suggested_role=sug.owner_role,
            obligation=obligation,
            mapped_policies=mapped_policies,
        )
        desc = sug.action_description
        if eligibility.is_optional_improvement and "[OPTIONAL IMPROVEMENT" not in desc.upper():
            desc = f"[OPTIONAL IMPROVEMENT — NOT A COMPLIANCE GAP] {desc}"

        created_actions.append(
            ActionCreate(
                finding_id=finding.id,
                action_title=sug.action_title,
                action_description=desc,
                action_reason=sug.reason,
                remediation_type=sug.remediation_type,
                department=dept,
                owner_role=owner_role,
                assigned_owner=None,
                priority=sug.priority,
                regulatory_deadline=due_rec.regulatory_deadline,
                suggested_due_date=due_rec.suggested_due_date,
                approved_due_date=None,
                due_date_basis=due_rec.due_date_basis,
                dependencies=sug.dependencies,
                verification_criteria=sug.verification_criteria,
                source_obligation_ids=sug.source_obligation_ids,
                source_policy_ids=sug.source_policy_ids,
                action_status=ActionStatus.DRAFT,
                generation_status=ActionGenerationStatus.DRAFT,
                manual_review_reason=parsed.manual_review_reason,
                generation_summary=parsed.generation_summary,
                assumptions=parsed.assumptions,
                generation_version=eff_version,
                is_current=True,
                idempotency_key=idempotency_key,
            )
        )

    return ActionPlanGenerationResult(
        finding_id=finding.id,
        obligation_id=obligation.id,
        generation_status=ActionGenerationStatus.DRAFT,
        actions=created_actions,
        manual_review_reason=parsed.manual_review_reason,
        assumptions=parsed.assumptions,
        generation_summary=parsed.generation_summary,
        due_date_recommendation=due_rec,
        llm_used=True,
        llm_cached=llm_resp.cached,
    )


def generate_corrective_actions(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Generate corrective action recommendations for finding dicts (Stage 1 compatibility wrapper)."""
    outputs: list[dict[str, Any]] = []
    for item in findings:
        fid = str(item.get("finding_id") or item.get("id") or "").strip()
        if not fid:
            raise ValidationError("Each finding dict must include 'finding_id' or 'id'.")
        res = generate_actions_for_finding(fid)
        outputs.append(res.model_dump())
    return outputs
