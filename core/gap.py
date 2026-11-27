"""Semantic compliance gap analysis, requirement decomposition, and deterministic aggregation (Stage 7)."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.models import ComponentCoverageStatus, GapAnalysisResponse, RequirementComponent
from ai.prompt_manager import PromptManager
from config.settings import Settings, get_settings
from core.compliance_references import (
    find_matching_controls,
    format_organization_profile_context,
)
from core.llm import LLMService, get_llm_service
from core.review_priority import ReviewPriorityAssessment, calculate_review_priority
from core.scoring import SeverityAssessment, calculate_severity_score
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    CoverageStatus,
    EvidenceType,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationPolicyMappingRecord,
    ObligationRecord,
    ObligationType,
    PolicyChunkRecord,
    PolicyRecord,
    PolicySourceType,
)
from utils.exceptions import LLMNotConfiguredError, LLMProviderError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.gap")

_ACTION_CONJUNCTION_RE = re.compile(
    r"(?:;\s+|,\s*and\s+(?=(?:establish|maintain|review|submit|report|notify|obtain|ensure|monitor|document|retain|implement|conduct|verify|update|shall|must|should|prohibit|refrain)\b)"
    r"|,\s+(?=(?:establish|maintain|review|submit|report|notify|obtain|ensure|monitor|document|retain|implement|conduct|verify|update)\b)"
    r"|\s+and\s+(?=(?:review|submit|report|notify|obtain|maintain|document|retain|ensure|monitor|implement|conduct|verify|update)\b))",
    re.IGNORECASE,
)
_BOARD_APPROVAL_RE = re.compile(r"\bboard[- ]approved\b|\bapproved by (?:the )?board\b", re.IGNORECASE)


class EvidenceCandidate(BaseModel):
    """Normalized policy/control evidence item prepared for Stage 7 analysis and traceability."""

    evidence_id: str
    mapping_id: str | None = None
    policy_id: str
    policy_title: str
    policy_version: int = 1
    source_type: str
    chunk_id: str | None = None
    section_reference: str | None = None
    page_number: int | None = None
    department: str | None = None
    coverage_status: str | None = None
    verification_status: EvidenceVerificationStatus = EvidenceVerificationStatus.MISSING_EVIDENCE
    similarity_score: float | None = None
    evidence_text: str
    mapping_reason: str | None = None
    covered_components: list[str] = Field(default_factory=list)
    uncovered_components: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class TraceableEvidenceRecord(BaseModel):
    """Evidence payload ready for persistence in `finding_evidence`."""

    mapping_id: str | None = None
    evidence_type: EvidenceType
    source_id: str
    source_reference: str
    evidence_text: str
    evidence_source: str
    verification_status: str | None = None
    page_number: int | None = None
    relevance_score: float | None = None


class GapAnalysisResult(BaseModel):
    """Complete deterministic + semantic Stage 7 gap assessment for one obligation."""

    obligation_id: str
    overall_status: FindingStatus
    components: list[RequirementComponent] = Field(default_factory=list)
    covered_components: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    partial_requirements: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    analysis_notes: list[str] = Field(default_factory=list)
    overall_explanation: str
    gap_description: str
    severity_assessment: SeverityAssessment
    priority_assessment: ReviewPriorityAssessment
    evidence_records: list[TraceableEvidenceRecord] = Field(default_factory=list)
    mapping_ids: list[str] = Field(default_factory=list)
    evidence_status_summary: str
    has_unsupported_evidence_ref: bool = False
    mapping_incomplete: bool = False
    llm_used: bool = False
    llm_cached: bool = False
    mapping_version_tag: str = "none"


def decompose_obligation_requirements(obligation: ObligationRecord) -> list[dict[str, str]]:
    """Deterministically break an obligation into granular, assessable material components."""
    raw = obligation.requirement.strip()
    if not raw:
        return []

    raw_cleaned = raw.rstrip(".")
    base_type = (
        "PROHIBITION"
        if obligation.obligation_type == ObligationType.PROHIBITION
        else "CORE_REQUIREMENT"
    )

    # First check explicit numbered/lettered sub-clauses inside text (e.g., "(a) ...; (b) ...")
    marker_parts = [
        p.strip(" ;,.")
        for p in re.split(r"(?:^|\s)(?:\([a-z0-9]+\)|\(\w+\))\s+", raw_cleaned, flags=re.IGNORECASE)
        if p and p.strip(" ;,.")
    ]
    if len(marker_parts) > 1:
        segments = marker_parts
    else:
        segments = [
            s.strip(" ;,.") for s in _ACTION_CONJUNCTION_RE.split(raw_cleaned) if s and s.strip(" ;,.")
        ]
    if not segments:
        segments = [raw_cleaned]

    drafts: list[dict[str, str]] = []
    seen_texts: set[str] = set()

    def _add_component(text: str, comp_type: str) -> None:
        cleaned = re.sub(r"\s+", " ", text).strip(" ;,.")
        if not cleaned:
            return
        norm = cleaned.lower()
        if norm in seen_texts:
            return
        seen_texts.add(norm)
        drafts.append(
            {
                "component_id": f"COMP-{len(drafts) + 1}",
                "requirement_text": cleaned,
                "component_type": comp_type,
            }
        )

    for seg in segments:
        inferred_type = base_type
        low = seg.lower()
        if any(k in low for k in ("evidence", "record", "audit trail", "retain", "documentation")):
            inferred_type = "RECORD_KEEPING"
        elif any(k in low for k in ("report", "notify", "disclose", "submit")):
            inferred_type = "REPORTING"
        elif any(k in low for k in ("review", "annual", "quarterly", "monthly", "within ")):
            inferred_type = "TIMING_FREQUENCY"
        elif (
            "board" in low
            and ("approv" in low or "oversight" in low)
            and not any(v in low for v in ("establish", "implement", "adopt", "create"))
        ):
            inferred_type = "APPROVAL_GOVERNANCE"
        _add_component(seg, inferred_type)

    # Extract embedded Board-approval qualifier when paired with policy creation
    if _BOARD_APPROVAL_RE.search(raw_cleaned) and not any(
        d["component_type"] == "APPROVAL_GOVERNANCE" for d in drafts
    ):
        _add_component("Obtain Board approval for the policy/framework.", "APPROVAL_GOVERNANCE")

    # Add applicability condition as a checkable component when conditional
    if obligation.applicability_conditions and obligation.applicability_conditions.strip():
        cond_text = obligation.applicability_conditions.strip()
        if cond_text.lower() not in raw_cleaned.lower():
            _add_component(f"Applicability condition: {cond_text}", "APPLICABILITY_CONDITION")

    return drafts


def aggregate_gap_status(
    *,
    components: list[RequirementComponent],
    citation_status: CitationStatus,
    applicability_status: ApplicabilityStatus,
    explicit_not_applicable: bool,
    has_policies_in_repo: bool,
    has_retrieved_evidence: bool,
    repository_complete: bool,
    has_unsupported_evidence_ref: bool,
    has_unverified_policy_evidence: bool,
    contradictions: list[str],
    ambiguity_flag: bool,
) -> tuple[FindingStatus, list[str]]:
    """Deterministically compute overall FindingStatus from component statuses & reliability rules."""
    notes: list[str] = []

    if explicit_not_applicable:
        if all(c.coverage_status == ComponentCoverageStatus.NOT_APPLICABLE for c in components):
            return FindingStatus.NOT_APPLICABLE, ["Explicit non-applicability verified by rules."]
        notes.append("Explicit non-applicability flagged.")
        return FindingStatus.NOT_APPLICABLE, notes

    if citation_status in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        notes.append(
            f"Regulatory citation status is '{citation_status.value}'; routed to Manual Check."
        )
        return FindingStatus.MANUAL_CHECK, notes

    if not has_policies_in_repo:
        if repository_complete:
            notes.append(
                "No internal policies/controls exist and repository completeness was confirmed; "
                "classified as No Policy."
            )
            return FindingStatus.NO_POLICY, notes
        notes.append(
            "No internal policy records found and repository completeness is unconfirmed; "
            "routed to Manual Check rather than assuming non-compliance."
        )
        return FindingStatus.MANUAL_CHECK, notes

    if not has_retrieved_evidence:
        if repository_complete:
            notes.append(
                "No matching policy/control passages retrieved despite confirmed complete repository; "
                "classified as No Policy."
            )
            return FindingStatus.NO_POLICY, notes
        notes.append(
            "No policy evidence retrieved; repository completeness is unconfirmed so routed to Manual Check."
        )
        return FindingStatus.MANUAL_CHECK, notes

    if has_unsupported_evidence_ref or has_unverified_policy_evidence:
        notes.append(
            "Supporting policy evidence failed independent verification or referenced unknown evidence IDs; "
            "routed to Manual Check."
        )
        return FindingStatus.MANUAL_CHECK, notes

    statuses = [c.coverage_status for c in components]
    if any(s == ComponentCoverageStatus.UNCLEAR for s in statuses):
        notes.append("At least one requirement component has UNCLEAR coverage; routed to Manual Check.")
        return FindingStatus.MANUAL_CHECK, notes

    if any(s == ComponentCoverageStatus.NOT_APPLICABLE for s in statuses):
        # Guard: LLM cannot independently exempt the organization without explicit_not_applicable
        notes.append(
            "Component marked NOT_APPLICABLE without explicit pre-established exemption; routed to Manual Check."
        )
        return FindingStatus.MANUAL_CHECK, notes

    if applicability_status == ApplicabilityStatus.UNKNOWN:
        notes.append("Obligation applicability is UNKNOWN; routed to Manual Check.")
        return FindingStatus.MANUAL_CHECK, notes

    if ambiguity_flag:
        notes.append("Obligation is flagged as ambiguous; routed to Manual Check.")
        return FindingStatus.MANUAL_CHECK, notes

    covered_cnt = sum(1 for s in statuses if s == ComponentCoverageStatus.COVERED)
    partial_cnt = sum(1 for s in statuses if s == ComponentCoverageStatus.PARTIALLY_COVERED)
    missing_cnt = sum(1 for s in statuses if s == ComponentCoverageStatus.NOT_COVERED)

    if contradictions:
        if covered_cnt > 0 or partial_cnt > 0:
            notes.append("Material contradiction alongside partial/covered components; classified as Partial.")
            return FindingStatus.PARTIAL, notes
        notes.append("Verified contradictory evidence with no covered components; classified as Non-Compliant.")
        return FindingStatus.NON_COMPLIANT, notes

    if covered_cnt == len(statuses):
        notes.append(
            "All material components have verified documented policy coverage "
            "(documented coverage only; does not establish operational compliance)."
        )
        return FindingStatus.COMPLIANT, notes

    if covered_cnt > 0 or partial_cnt > 0:
        notes.append("Some requirement components are covered while others are partial or missing.")
        return FindingStatus.PARTIAL, notes

    if missing_cnt == len(statuses):
        notes.append("Evaluated retrieved policies/controls address none of the material components.")
        return FindingStatus.NON_COMPLIANT, notes

    return FindingStatus.MANUAL_CHECK, notes


def _gather_evidence_candidates(
    obligation: ObligationRecord,
    *,
    db_path: Path | None,
) -> tuple[list[ObligationPolicyMappingRecord], list[EvidenceCandidate], bool]:
    """Assemble verified policy/control evidence from Stage 6 mappings and SQLite chunks."""
    active_policies = policy_repo.get_all_policies(active_only=True, db_path=db_path)
    policy_lookup: dict[str, PolicyRecord] = {
        p.id: p for p in policy_repo.get_all_policies(active_only=False, db_path=db_path)
    }
    mappings = policy_repo.get_mappings_by_obligation(
        obligation.id, current_only=True, db_path=db_path
    )

    candidates: list[EvidenceCandidate] = []
    for idx, m in enumerate(mappings, start=1):
        pol = policy_lookup.get(m.policy_id)
        chunk: PolicyChunkRecord | None = (
            policy_repo.get_policy_chunk_by_id(m.chunk_id, db_path=db_path)
            if m.chunk_id
            else None
        )
        raw_text = (m.evidence_quote or "").strip()
        if not raw_text and chunk is not None:
            raw_text = chunk.chunk_text.strip()
        elif not raw_text and pol is not None:
            raw_text = pol.text.strip()[:1500]
        if not raw_text:
            continue

        pol_title = (pol.title or pol.source) if pol else m.policy_id
        source_type = pol.source_type.value if pol else PolicySourceType.POLICY.value
        candidates.append(
            EvidenceCandidate(
                evidence_id=f"EV-{len(candidates) + 1}",
                mapping_id=m.id,
                policy_id=m.policy_id,
                policy_title=pol_title,
                policy_version=m.policy_version,
                source_type=source_type,
                chunk_id=m.chunk_id,
                section_reference=m.section_reference or (chunk.section_number if chunk else None),
                page_number=m.source_page_number or (chunk.page_number if chunk else None),
                department=pol.department if pol else None,
                coverage_status=m.coverage_status.value if m.coverage_status else None,
                verification_status=m.evidence_verification_status,
                similarity_score=m.similarity_score,
                evidence_text=raw_text,
                mapping_reason=m.mapping_reason,
                covered_components=list(m.covered_components),
                uncovered_components=list(m.uncovered_components),
                conflicting_evidence=list(m.conflicting_evidence),
                uncertainties=list(m.uncertainties),
            )
        )

    return mappings, candidates, bool(active_policies)


def _format_components_for_prompt(drafts: list[dict[str, str]]) -> str:
    return "\n".join(
        f"- {d['component_id']} ({d['component_type']}): {d['requirement_text']}"
        for d in drafts
    )


def _format_evidence_for_prompt(candidates: list[EvidenceCandidate]) -> str:
    blocks: list[str] = []
    for c in candidates:
        blocks.append(
            f"[{c.evidence_id} | Mapping ID: {c.mapping_id} | Policy: {c.policy_title} "
            f"(v{c.policy_version}, {c.source_type}) | Section: {c.section_reference or 'N/A'} | "
            f"Page: {c.page_number or 'N/A'} | Department: {c.department or 'N/A'} | "
            f"Stage 6 Coverage: {c.coverage_status or 'N/A'} | "
            f"Evidence Verification: {c.verification_status.value}]\n"
            f"Quotation/Passage: {c.evidence_text}\n"
            f"Mapping Rationale: {c.mapping_reason or 'N/A'}\n"
            f"Pre-identified Covered: {c.covered_components}\n"
            f"Pre-identified Uncovered: {c.uncovered_components}\n"
            f"Pre-identified Conflicts: {c.conflicting_evidence}"
        )
    return "\n\n---\n\n".join(blocks)


def _build_traceable_evidence(
    *,
    obligation: ObligationRecord,
    source_doc_title: str,
    source_authority: str,
    clause_number: str | None,
    clause_text: str | None,
    candidates: list[EvidenceCandidate],
    mappings: list[ObligationPolicyMappingRecord],
) -> list[TraceableEvidenceRecord]:
    """Assemble deduplicated evidence records linking finding to regulatory & internal sources."""
    records: list[TraceableEvidenceRecord] = [
        TraceableEvidenceRecord(
            mapping_id=None,
            evidence_type=EvidenceType.REGULATORY_SOURCE,
            source_id=obligation.id,
            source_reference=f"{source_doc_title} ({source_authority}) | Clause {clause_number or 'Unnumbered'}",
            evidence_text=obligation.source_quote,
            evidence_source=f"{source_doc_title} | Clause {clause_number or 'Unnumbered'}",
            verification_status=obligation.citation_status.value,
            page_number=obligation.source_page_number,
            relevance_score=obligation.citation_match_score,
        )
    ]
    if clause_text and clause_text.strip() and clause_text.strip() != obligation.source_quote.strip():
        records.append(
            TraceableEvidenceRecord(
                mapping_id=None,
                evidence_type=EvidenceType.REGULATORY_CLAUSE,
                source_id=obligation.clause_id,
                source_reference=f"Clause {clause_number or 'Unnumbered'}",
                evidence_text=clause_text.strip()[:4000],
                evidence_source=f"{source_doc_title} | Full Clause",
                verification_status=obligation.citation_status.value,
                page_number=obligation.source_page_number,
                relevance_score=1.0,
            )
        )

    for c in candidates:
        ev_type = (
            EvidenceType.INTERNAL_CONTROL
            if c.source_type.lower() == "control"
            else EvidenceType.INTERNAL_POLICY_RECORD
        )
        records.append(
            TraceableEvidenceRecord(
                mapping_id=c.mapping_id,
                evidence_type=ev_type,
                source_id=c.policy_id,
                source_reference=(
                    f"{c.policy_title} v{c.policy_version} | Section {c.section_reference or 'N/A'}"
                ),
                evidence_text=c.evidence_text,
                evidence_source=f"{c.policy_title} (v{c.policy_version})",
                verification_status=c.verification_status.value,
                page_number=c.page_number,
                relevance_score=c.similarity_score,
            )
        )
        if c.mapping_reason:
            records.append(
                TraceableEvidenceRecord(
                    mapping_id=c.mapping_id,
                    evidence_type=EvidenceType.MAPPING_ANALYSIS,
                    source_id=c.mapping_id or c.policy_id,
                    source_reference=f"Stage 6 Mapping ({c.coverage_status or 'N/A'})",
                    evidence_text=c.mapping_reason,
                    evidence_source=f"Policy Mapping: {c.policy_title}",
                    verification_status=c.verification_status.value,
                    page_number=c.page_number,
                    relevance_score=c.similarity_score,
                )
            )
    if not candidates and mappings:
        for m in mappings:
            if m.mapping_reason:
                records.append(
                    TraceableEvidenceRecord(
                        mapping_id=m.id,
                        evidence_type=EvidenceType.MAPPING_ANALYSIS,
                        source_id=m.id,
                        source_reference=f"Stage 6 Mapping ({m.coverage_status.value if m.coverage_status else 'N/A'})",
                        evidence_text=m.mapping_reason,
                        evidence_source=f"Policy Mapping {m.policy_id}",
                        verification_status=m.evidence_verification_status.value,
                        page_number=m.source_page_number,
                        relevance_score=m.similarity_score,
                    )
                )
    return records


def analyze_obligation_gap(
    obligation_id: str,
    *,
    repository_complete: bool = False,
    explicit_not_applicable: bool = False,
    reference_date: date | None = None,
    analysis_version: str | None = None,
    db_path: Path | None = None,
    llm_service: LLMService | None = None,
    prompt_manager: PromptManager | None = None,
    settings: Settings | None = None,
) -> GapAnalysisResult:
    """Analyze compliance gaps and compute deterministic severity & review priority for one obligation."""
    if not obligation_id or not obligation_id.strip():
        raise ValidationError("obligation_id must not be empty.")

    initialize_database(db_path=db_path)
    cfg = settings or get_settings()
    eff_analysis_version = (analysis_version or cfg.gap_analysis_version).strip()

    obligation = obligation_repo.get_obligation_by_id(obligation_id, db_path=db_path)
    if obligation is None:
        raise ValidationError(f"Obligation not found: {obligation_id}")

    clause = clause_repo.get_clause_by_id(obligation.clause_id, db_path=db_path)
    document = (
        doc_repo.get_document_by_id(clause.document_id, db_path=db_path)
        if clause is not None
        else None
    )
    doc_title = document.title if document else "Unknown Document"
    authority = document.authority.value if document else "Unknown"
    clause_num = clause.clause_number if clause else None
    clause_text = clause.clause_text if clause else None

    drafts = decompose_obligation_requirements(obligation)
    mappings, candidates, has_policies_in_repo = _gather_evidence_candidates(
        obligation, db_path=db_path
    )
    candidates_by_id = {c.evidence_id: c for c in candidates}
    mapping_version_tag = (
        ",".join(sorted({m.mapping_version for m in mappings})) if mappings else "none"
    )
    evidence_records = _build_traceable_evidence(
        obligation=obligation,
        source_doc_title=doc_title,
        source_authority=authority,
        clause_number=clause_num,
        clause_text=clause_text,
        candidates=candidates,
        mappings=mappings,
    )

    mapping_incomplete = not mappings or any(
        m.coverage_status is None or m.coverage_status == CoverageStatus.UNCLEAR
        for m in mappings
    )
    has_retrieved_evidence = bool(candidates)
    ev_statuses_present = [c.verification_status for c in candidates]
    has_unverified_policy_ev = any(
        s == EvidenceVerificationStatus.UNVERIFIED for s in ev_statuses_present
    )

    # Non-LLM deterministic early exits where evidence cannot or need not be interpreted semantically
    if explicit_not_applicable:
        components = [
            RequirementComponent(
                component_id=d["component_id"],
                requirement_text=d["requirement_text"],
                component_type=d["component_type"],
                coverage_status=ComponentCoverageStatus.NOT_APPLICABLE,
                supporting_evidence_ids=[],
                gap_description=None,
                reasoning="Explicit non-applicability verified before semantic evaluation.",
                uncertainty_reason=None,
            )
            for d in drafts
        ]
        overall_status, agg_notes = aggregate_gap_status(
            components=components,
            citation_status=obligation.citation_status,
            applicability_status=obligation.applicability_status,
            explicit_not_applicable=True,
            has_policies_in_repo=has_policies_in_repo,
            has_retrieved_evidence=has_retrieved_evidence,
            repository_complete=repository_complete,
            has_unsupported_evidence_ref=False,
            has_unverified_policy_evidence=has_unverified_policy_ev,
            contradictions=[],
            ambiguity_flag=obligation.ambiguity_flag,
        )
        sev = calculate_severity_score(
            obligation_type=obligation.obligation_type,
            overall_status=overall_status,
            settings=cfg,
        )
        prio = calculate_review_priority(
            citation_status=obligation.citation_status,
            evidence_statuses=ev_statuses_present,
            applicability_status=obligation.applicability_status,
            ambiguity_flag=obligation.ambiguity_flag,
            mapping_incomplete=False,
            severity=sev.severity,
            settings=cfg,
        )
        return GapAnalysisResult(
            obligation_id=obligation.id,
            overall_status=overall_status,
            components=components,
            overall_explanation="Requirement explicitly marked Not Applicable based on verified applicability criteria.",
            gap_description="None (Not Applicable).",
            severity_assessment=sev,
            priority_assessment=prio,
            evidence_records=evidence_records,
            mapping_ids=[m.id for m in mappings],
            evidence_status_summary="Explicitly Not Applicable",
            analysis_notes=agg_notes,
            mapping_incomplete=False,
            llm_used=False,
            mapping_version_tag=mapping_version_tag,
        )

    if obligation.citation_status in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        components = [
            RequirementComponent(
                component_id=d["component_id"],
                requirement_text=d["requirement_text"],
                component_type=d["component_type"],
                coverage_status=ComponentCoverageStatus.UNCLEAR,
                supporting_evidence_ids=[],
                gap_description="Cannot assess coverage until regulatory citation is verified.",
                reasoning=(
                    f"Regulatory citation verification status is '{obligation.citation_status.value}'; "
                    "unverified source citations must not be treated as confirmed obligations."
                ),
                uncertainty_reason=f"Citation verification status is {obligation.citation_status.value}.",
            )
            for d in drafts
        ]
        uncertainties = [
            f"Regulatory source citation status is '{obligation.citation_status.value}'; human verification required."
        ]
        overall_status = FindingStatus.MANUAL_CHECK
        sev = calculate_severity_score(
            obligation_type=obligation.obligation_type,
            overall_status=overall_status,
            unclear_count=len(components),
            deadline_type=obligation.deadline_type,
            deadline_date=obligation.deadline_date,
            reference_date=reference_date,
            citation_status=obligation.citation_status,
            evidence_statuses=ev_statuses_present,
            settings=cfg,
        )
        prio = calculate_review_priority(
            citation_status=obligation.citation_status,
            evidence_statuses=ev_statuses_present,
            applicability_status=obligation.applicability_status,
            ambiguity_flag=obligation.ambiguity_flag,
            has_unclear_components=True,
            mapping_incomplete=mapping_incomplete,
            severity=sev.severity,
            settings=cfg,
        )
        return GapAnalysisResult(
            obligation_id=obligation.id,
            overall_status=overall_status,
            components=components,
            uncertainties=uncertainties,
            overall_explanation=(
                f"Regulatory citation is '{obligation.citation_status.value}'. Routed to Manual Check "
                "without generating ungrounded compliance claims."
            ),
            gap_description="Pending regulatory source citation confirmation.",
            severity_assessment=sev,
            priority_assessment=prio,
            evidence_records=evidence_records,
            mapping_ids=[m.id for m in mappings],
            evidence_status_summary=f"Regulatory Citation: {obligation.citation_status.value}",
            mapping_incomplete=mapping_incomplete,
            llm_used=False,
            mapping_version_tag=mapping_version_tag,
        )

    if not has_policies_in_repo or not has_retrieved_evidence:
        comp_status = (
            ComponentCoverageStatus.NOT_COVERED
            if repository_complete
            else ComponentCoverageStatus.UNCLEAR
        )
        reason_text = (
            "No relevant policy or control evidence found and repository completeness is confirmed."
            if repository_complete
            else "No internal policy evidence retrieved; repository completeness is unconfirmed."
        )
        components = [
            RequirementComponent(
                component_id=d["component_id"],
                requirement_text=d["requirement_text"],
                component_type=d["component_type"],
                coverage_status=comp_status,
                supporting_evidence_ids=[],
                gap_description="No supporting internal policy or control quotation retrieved.",
                reasoning=reason_text,
                uncertainty_reason=None if repository_complete else reason_text,
            )
            for d in drafts
        ]
        overall_status, agg_notes = aggregate_gap_status(
            components=components,
            citation_status=obligation.citation_status,
            applicability_status=obligation.applicability_status,
            explicit_not_applicable=False,
            has_policies_in_repo=has_policies_in_repo,
            has_retrieved_evidence=has_retrieved_evidence,
            repository_complete=repository_complete,
            has_unsupported_evidence_ref=False,
            has_unverified_policy_evidence=False,
            contradictions=[],
            ambiguity_flag=obligation.ambiguity_flag,
        )
        missing_reqs = (
            [c.requirement_text for c in components]
            if comp_status == ComponentCoverageStatus.NOT_COVERED
            else []
        )
        uncertainties = [] if repository_complete else [reason_text]
        sev = calculate_severity_score(
            obligation_type=obligation.obligation_type,
            overall_status=overall_status,
            missing_count=len(missing_reqs),
            unclear_count=0 if repository_complete else len(components),
            deadline_type=obligation.deadline_type,
            deadline_date=obligation.deadline_date,
            reference_date=reference_date,
            citation_status=obligation.citation_status,
            evidence_statuses=[],
            settings=cfg,
        )
        prio = calculate_review_priority(
            citation_status=obligation.citation_status,
            evidence_statuses=[],
            applicability_status=obligation.applicability_status,
            ambiguity_flag=obligation.ambiguity_flag,
            has_unclear_components=not repository_complete,
            mapping_incomplete=True,
            severity=sev.severity,
            settings=cfg,
        )
        return GapAnalysisResult(
            obligation_id=obligation.id,
            overall_status=overall_status,
            components=components,
            missing_requirements=missing_reqs,
            uncertainties=uncertainties,
            analysis_notes=agg_notes,
            overall_explanation=reason_text,
            gap_description=(
                "Missing internal policy/control coverage across all components."
                if repository_complete
                else "Insufficient internal policy evidence retrieved; manual verification required."
            ),
            severity_assessment=sev,
            priority_assessment=prio,
            evidence_records=evidence_records,
            mapping_ids=[m.id for m in mappings],
            evidence_status_summary="No Policy Evidence Retrieved",
            mapping_incomplete=True,
            llm_used=False,
            mapping_version_tag=mapping_version_tag,
        )

    # Semantic component comparison via centralized Stage 4 LLMService
    service = llm_service or get_llm_service(cfg)
    if not service.get_health_status().available:
        raise LLMNotConfiguredError(
            service.get_health_status().status_message
            or "Gemini LLM service is unavailable; gap analysis cannot proceed."
        )

    org_ctx = format_organization_profile_context()
    matched_controls = find_matching_controls(obligation.requirement, limit=3)
    ctrl_ctx = ""
    if matched_controls:
        ctrl_lines = [
            f"- {c.control_id}: {c.description} (Policy: {c.linked_policy}, Owner: {c.owner_role}, Status: {c.status}, Frequency: {c.frequency})"
            for c in matched_controls
        ]
        ctrl_ctx = "\n\nMatched Control Register Entries:\n" + "\n".join(ctrl_lines)

    evidence_text = _format_evidence_for_prompt(candidates)
    if org_ctx or ctrl_ctx:
        evidence_text = f"{evidence_text}\n\n{org_ctx}{ctrl_ctx}".strip()

    pm = prompt_manager or PromptManager()
    rendered_prompt = pm.render_prompt(
        "gap_analysis.txt",
        {
            "analysis_version": eff_analysis_version,
            "extraction_version": obligation.extraction_version or "none",
            "mapping_version": mapping_version_tag,
            "obligation_id": obligation.id,
            "source_reference": f"{doc_title} ({authority}) | Clause {clause_num or 'Unnumbered'} | Page {obligation.source_page_number or 'N/A'}",
            "obligation_type": obligation.obligation_type.value,
            "requirement": obligation.requirement,
            "regulatory_action": obligation.regulatory_action or "Not specified",
            "applicable_entity": obligation.applicable_entity or "Not specified",
            "applicability_status": obligation.applicability_status.value,
            "applicability_conditions": obligation.applicability_conditions or "None stated",
            "deadline_text": obligation.deadline_text or "Not specified",
            "deadline_date": obligation.deadline_date or "N/A",
            "deadline_type": obligation.deadline_type.value,
            "responsible_function": obligation.responsible_function or "Not specified",
            "citation_status": obligation.citation_status.value,
            "source_quote": obligation.source_quote,
            "decomposed_components": _format_components_for_prompt(drafts),
            "supplied_evidence": evidence_text,
        },
    )

    llm_resp = service.generate_structured(rendered_prompt, GapAnalysisResponse)
    if not llm_resp.success or llm_resp.parsed_data is None:
        err_msg = llm_resp.error or "; ".join(llm_resp.validation_errors) or "LLM gap analysis failed."
        raise LLMProviderError(err_msg)

    parsed = llm_resp.parsed_data

    # Python validation of LLM evidence references and verification statuses
    has_unsupported_ref = False
    validated_components: list[RequirementComponent] = []
    uncertainties = list(parsed.uncertainties)
    analysis_notes = list(parsed.analysis_notes)

    for comp in parsed.components:
        valid_ids: list[str] = []
        rejected_ids: list[str] = []
        for ev_id in comp.supporting_evidence_ids:
            if ev_id in candidates_by_id:
                valid_ids.append(ev_id)
            else:
                rejected_ids.append(ev_id)
                has_unsupported_ref = True

        new_status = comp.coverage_status
        new_reasoning = comp.reasoning
        new_uncertainty = comp.uncertainty_reason

        if rejected_ids:
            uncertainties.append(
                f"Component {comp.component_id} cited unsupported evidence ID(s): {rejected_ids}."
            )
            new_reasoning += f" [Application rejected unknown evidence reference(s): {rejected_ids}.]"

        # Guard: LLM cannot unilaterally classify a requirement NOT_APPLICABLE without Python rule confirmation
        if new_status == ComponentCoverageStatus.NOT_APPLICABLE:
            new_status = ComponentCoverageStatus.UNCLEAR
            new_uncertainty = (
                "Exemption/not-applicable determination requires explicit regulatory applicability confirmation."
            )
            uncertainties.append(new_uncertainty)

        # Guard: COVERED / PARTIALLY_COVERED cannot rely on UNVERIFIED policy quotations or zero valid IDs
        if new_status in {
            ComponentCoverageStatus.COVERED,
            ComponentCoverageStatus.PARTIALLY_COVERED,
        }:
            cited_candidates = [candidates_by_id[eid] for eid in valid_ids]
            if not cited_candidates:
                new_status = ComponentCoverageStatus.UNCLEAR
                new_uncertainty = (
                    "No valid supporting evidence ID remained after verification."
                )
                uncertainties.append(
                    f"Component {comp.component_id} downgraded to UNCLEAR due to missing/unsupported evidence IDs."
                )
            elif any(
                c.verification_status in {EvidenceVerificationStatus.UNVERIFIED, EvidenceVerificationStatus.MISSING_EVIDENCE}
                for c in cited_candidates
            ):
                new_status = ComponentCoverageStatus.UNCLEAR
                new_uncertainty = (
                    "Cited policy quotation failed exact/probable verification and cannot confirm coverage."
                )
                uncertainties.append(
                    f"Component {comp.component_id} downgraded to UNCLEAR because cited evidence is UNVERIFIED."
                )

        validated_components.append(
            comp.model_copy(
                update={
                    "coverage_status": new_status,
                    "supporting_evidence_ids": valid_ids,
                    "reasoning": new_reasoning,
                    "uncertainty_reason": new_uncertainty,
                }
            )
        )

    contradictions = list(parsed.contradictions)
    # Include Stage 6 detected conflicting evidence items cleanly if omitted
    for c in candidates:
        for ce in c.conflicting_evidence:
            if ce not in contradictions:
                contradictions.append(ce)

    overall_status, agg_notes = aggregate_gap_status(
        components=validated_components,
        citation_status=obligation.citation_status,
        applicability_status=obligation.applicability_status,
        explicit_not_applicable=False,
        has_policies_in_repo=has_policies_in_repo,
        has_retrieved_evidence=has_retrieved_evidence,
        repository_complete=repository_complete,
        has_unsupported_evidence_ref=has_unsupported_ref,
        has_unverified_policy_evidence=has_unverified_policy_ev,
        contradictions=contradictions,
        ambiguity_flag=obligation.ambiguity_flag,
    )
    analysis_notes.extend(agg_notes)

    covered_list = [
        c.requirement_text
        for c in validated_components
        if c.coverage_status == ComponentCoverageStatus.COVERED
    ]
    partial_list = [
        c.gap_description or c.requirement_text
        for c in validated_components
        if c.coverage_status == ComponentCoverageStatus.PARTIALLY_COVERED
    ] + [item for item in parsed.partial_requirements if item not in {
        c.gap_description or c.requirement_text for c in validated_components
    }]
    missing_list = [
        c.gap_description or c.requirement_text
        for c in validated_components
        if c.coverage_status == ComponentCoverageStatus.NOT_COVERED
    ]
    for mr in parsed.missing_requirements:
        if mr not in missing_list and any(
            c.coverage_status in {ComponentCoverageStatus.NOT_COVERED, ComponentCoverageStatus.PARTIALLY_COVERED}
            for c in validated_components
        ):
            missing_list.append(mr)

    unclear_cnt = sum(1 for c in validated_components if c.coverage_status == ComponentCoverageStatus.UNCLEAR)
    sev = calculate_severity_score(
        obligation_type=obligation.obligation_type,
        overall_status=overall_status,
        covered_count=len(covered_list),
        partial_count=sum(1 for c in validated_components if c.coverage_status == ComponentCoverageStatus.PARTIALLY_COVERED),
        missing_count=sum(1 for c in validated_components if c.coverage_status == ComponentCoverageStatus.NOT_COVERED),
        unclear_count=unclear_cnt,
        deadline_type=obligation.deadline_type,
        deadline_date=obligation.deadline_date,
        reference_date=reference_date,
        citation_status=obligation.citation_status,
        evidence_statuses=ev_statuses_present,
        has_contradiction=bool(contradictions),
        settings=cfg,
    )
    prio = calculate_review_priority(
        citation_status=obligation.citation_status,
        evidence_statuses=ev_statuses_present,
        has_unsupported_evidence_ref=has_unsupported_ref,
        applicability_status=obligation.applicability_status,
        has_contradiction=bool(contradictions),
        ambiguity_flag=obligation.ambiguity_flag,
        has_unclear_components=unclear_cnt > 0,
        mapping_incomplete=mapping_incomplete or not repository_complete,
        severity=sev.severity,
        settings=cfg,
    )

    if overall_status == FindingStatus.COMPLIANT:
        gap_desc = "None identified in documented policies/controls (operational effectiveness requires separate verification)."
    elif missing_list or partial_list:
        gap_desc = "; ".join(missing_list + partial_list)
    elif contradictions:
        gap_desc = "; ".join(contradictions)
    else:
        gap_desc = parsed.overall_explanation

    ev_status_summary = ", ".join(sorted({s.value for s in ev_statuses_present})) or "None"

    return GapAnalysisResult(
        obligation_id=obligation.id,
        overall_status=overall_status,
        components=validated_components,
        covered_components=covered_list,
        missing_requirements=missing_list,
        partial_requirements=partial_list,
        contradictions=contradictions,
        uncertainties=uncertainties,
        analysis_notes=analysis_notes,
        overall_explanation=parsed.overall_explanation,
        gap_description=gap_desc,
        severity_assessment=sev,
        priority_assessment=prio,
        evidence_records=evidence_records,
        mapping_ids=[m.id for m in mappings],
        evidence_status_summary=ev_status_summary,
        has_unsupported_evidence_ref=has_unsupported_ref,
        mapping_incomplete=mapping_incomplete,
        llm_used=True,
        llm_cached=llm_resp.cached,
        mapping_version_tag=mapping_version_tag,
    )


def analyze_compliance_gaps(mapped_obligations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Analyze gaps for mapped obligation dicts holding `obligation_id` (Stage 1 compatibility wrapper)."""
    results: list[dict[str, Any]] = []
    for item in mapped_obligations:
        oid = str(item.get("obligation_id", "")).strip()
        if not oid:
            raise ValidationError("Each item in mapped_obligations must include 'obligation_id'.")
        res = analyze_obligation_gap(oid)
        results.append(res.model_dump())
    return results
