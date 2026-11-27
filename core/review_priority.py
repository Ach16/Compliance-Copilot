"""Independent review priority calculation separate from regulatory gap severity (Stage 7)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from config.settings import Settings, get_settings
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    EvidenceVerificationStatus,
    ReviewPriorityLevel,
    SeverityLevel,
)


class ReviewPriorityAssessment(BaseModel):
    """Explainable compliance officer review-queue prioritization."""

    priority_level: ReviewPriorityLevel
    priority_score: int = Field(ge=0)
    priority_factors: dict[str, int] = Field(default_factory=dict)
    rationale: str


def map_score_to_priority_level(
    score: int, settings: Settings | None = None
) -> ReviewPriorityLevel:
    """Map review-priority points into URGENT / HIGH / NORMAL / LOW categories."""
    cfg = settings or get_settings()
    if score <= cfg.priority_low_max:
        return ReviewPriorityLevel.LOW
    if score <= cfg.priority_normal_max:
        return ReviewPriorityLevel.NORMAL
    if score <= cfg.priority_high_max:
        return ReviewPriorityLevel.HIGH
    return ReviewPriorityLevel.URGENT


def calculate_review_priority(
    *,
    citation_status: CitationStatus | str = CitationStatus.EXACT_MATCH,
    evidence_statuses: list[EvidenceVerificationStatus | str] | None = None,
    has_unsupported_evidence_ref: bool = False,
    applicability_status: ApplicabilityStatus | str | None = ApplicabilityStatus.EXPLICIT,
    has_contradiction: bool = False,
    ambiguity_flag: bool = False,
    has_unclear_components: bool = False,
    mapping_incomplete: bool = False,
    severity: SeverityLevel | str = SeverityLevel.LOW,
    settings: Settings | None = None,
) -> ReviewPriorityAssessment:
    """Compute review priority independently of (and without modifying) severity score."""
    cfg = settings or get_settings()
    eff_citation = CitationStatus(citation_status)
    eff_severity = SeverityLevel(severity)
    eff_app = (
        ApplicabilityStatus(applicability_status)
        if applicability_status is not None
        else ApplicabilityStatus.UNKNOWN
    )
    ev_list = [EvidenceVerificationStatus(s) for s in (evidence_statuses or [])]

    factors: dict[str, int] = {
        "unverified_regulatory_citation": 0,
        "unverified_policy_evidence": 0,
        "uncertain_applicability": 0,
        "conflicting_policy_evidence": 0,
        "ambiguous_analysis": 0,
        "incomplete_extraction_or_mapping": 0,
        "high_or_critical_severity": 0,
    }
    reasons: list[str] = []

    if eff_citation in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        factors["unverified_regulatory_citation"] = 3
        reasons.append(f"Regulatory citation status is '{eff_citation.value}' (+3).")
    elif eff_citation == CitationStatus.PROBABLE_MATCH:
        factors["unverified_regulatory_citation"] = 2
        reasons.append("Regulatory citation is a probable match pending confirmation (+2).")

    if has_unsupported_evidence_ref or EvidenceVerificationStatus.UNVERIFIED in ev_list:
        factors["unverified_policy_evidence"] = 3
        reasons.append("Policy evidence quotation is unverified or unsupported (+3).")
    elif EvidenceVerificationStatus.PROBABLE_MATCH in ev_list:
        factors["unverified_policy_evidence"] = 2
        reasons.append("Policy evidence quotation is a probable match (+2).")

    if eff_app in {ApplicabilityStatus.UNKNOWN, ApplicabilityStatus.INFERRED}:
        factors["uncertain_applicability"] = 2
        reasons.append(f"Applicability scope is '{eff_app.value}' (+2).")

    if has_contradiction:
        factors["conflicting_policy_evidence"] = 2
        reasons.append("Conflicting internal policy/control statements detected (+2).")

    if ambiguity_flag or has_unclear_components:
        factors["ambiguous_analysis"] = 2
        reasons.append("Regulatory wording or component evaluation contains unresolved ambiguity (+2).")

    if mapping_incomplete:
        factors["incomplete_extraction_or_mapping"] = 2
        reasons.append("Upstream policy mapping or repository coverage is incomplete (+2).")

    if eff_severity in {SeverityLevel.CRITICAL, SeverityLevel.HIGH}:
        factors["high_or_critical_severity"] = 2
        reasons.append(f"Finding severity is {eff_severity.value} (+2).")

    total = sum(factors.values())
    level = map_score_to_priority_level(total, settings=cfg)
    if not reasons:
        reasons.append("No verification uncertainty or high-severity escalation triggers (+0).")

    rationale = (
        f"Review Priority={level.value} (score={total}) [thresholds: "
        f"0-{cfg.priority_low_max}=LOW, {cfg.priority_low_max + 1}-{cfg.priority_normal_max}=NORMAL, "
        f"{cfg.priority_normal_max + 1}-{cfg.priority_high_max}=HIGH, {cfg.priority_high_max + 1}+=URGENT]. "
        + " ".join(reasons)
    )
    return ReviewPriorityAssessment(
        priority_level=level,
        priority_score=total,
        priority_factors=factors,
        rationale=rationale,
    )
