"""Deterministic, configurable Python severity scoring framework for Stage 7."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from config.settings import Settings, get_settings
from database.schemas import (
    CitationStatus,
    DeadlineType,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationType,
    SeverityLevel,
)

# Mutually exclusive obligation-type points (documented controlled base)
OBLIGATION_TYPE_SCORES: dict[ObligationType, int] = {
    ObligationType.PROHIBITION: 25,
    ObligationType.MANDATORY: 20,
    ObligationType.CONDITIONAL: 15,
    ObligationType.REPORTING: 15,
    ObligationType.PROCEDURAL: 15,
    ObligationType.AMBIGUOUS: 10,
    ObligationType.ADVISORY: 5,
    ObligationType.NON_ACTIONABLE: 0,
}

# Mutually exclusive coverage-gap points
COVERAGE_GAP_SCORES: dict[str, int] = {
    "ALL_MISSING": 30,
    "PARTIAL_MAJOR": 20,
    "MINOR_INCOMPLETE": 10,
    "FULLY_COVERED": 0,
}


class SeverityAssessment(BaseModel):
    """Explainable deterministic severity score and level."""

    severity: SeverityLevel
    severity_score: int = Field(ge=0, le=100)
    score_breakdown: dict[str, int] = Field(default_factory=dict)
    rationale: str


def _classify_coverage_gap_tier(
    *,
    overall_status: FindingStatus,
    covered_count: int,
    partial_count: int,
    missing_count: int,
    unclear_count: int,
    contradiction_count: int,
) -> tuple[str, int, str]:
    """Select one mutually exclusive coverage-gap score tier without double-counting."""
    if overall_status in {FindingStatus.COMPLIANT, FindingStatus.NOT_APPLICABLE}:
        return "FULLY_COVERED", COVERAGE_GAP_SCORES["FULLY_COVERED"], "No missing documented requirement."

    if overall_status in {FindingStatus.NON_COMPLIANT, FindingStatus.NO_POLICY}:
        return "ALL_MISSING", COVERAGE_GAP_SCORES["ALL_MISSING"], "Material regulatory requirements lack documented coverage."

    if missing_count > 0 and covered_count == 0 and partial_count == 0:
        return "ALL_MISSING", COVERAGE_GAP_SCORES["ALL_MISSING"], "All evaluated requirement components are missing."

    if missing_count > 0 or partial_count > 1 or contradiction_count > 0:
        return "PARTIAL_MAJOR", COVERAGE_GAP_SCORES["PARTIAL_MAJOR"], "Partial coverage with missing or conflicting component(s)."

    if partial_count == 1 or unclear_count > 0:
        return "MINOR_INCOMPLETE", COVERAGE_GAP_SCORES["MINOR_INCOMPLETE"], "Minor incomplete coverage or unresolved verification gap."

    return "FULLY_COVERED", 0, "No material coverage gap identified."


def _score_deadline_urgency(
    *,
    deadline_type: DeadlineType,
    deadline_date: str | None,
    reference_date: date | None,
    overall_status: FindingStatus,
) -> tuple[int, str]:
    """Score deadline urgency strictly from explicit calendar dates and an explicit/valid reference date."""
    if overall_status in {FindingStatus.COMPLIANT, FindingStatus.NOT_APPLICABLE}:
        return 0, "No gap remediation urgency (status is Compliant/Not Applicable)."

    if deadline_type != DeadlineType.FIXED_DATE or not deadline_date:
        return 0, "No explicit calendar deadline available (relative/unspecified deadlines are not fabricated)."

    if reference_date is None:
        return 0, "No established reference date supplied for deadline comparison."

    try:
        parsed_due = date.fromisoformat(deadline_date.strip())
    except ValueError:
        return 0, f"Deadline date '{deadline_date}' is not an ISO calendar date."

    days_remaining = (parsed_due - reference_date).days
    if days_remaining < 0:
        return 20, f"Explicit deadline {parsed_due.isoformat()} is overdue by {abs(days_remaining)} day(s)."
    if days_remaining <= 30:
        return 15, f"Explicit deadline {parsed_due.isoformat()} is due within 30 days ({days_remaining}d)."
    if days_remaining <= 90:
        return 10, f"Explicit deadline {parsed_due.isoformat()} is due within 90 days ({days_remaining}d)."
    return 5, f"Explicit deadline {parsed_due.isoformat()} is due beyond 90 days ({days_remaining}d)."


def map_score_to_severity(score: int, settings: Settings | None = None) -> SeverityLevel:
    """Map numeric severity score `[0, 100]` to configurable SeverityLevel."""
    cfg = settings or get_settings()
    if score <= cfg.severity_low_max:
        return SeverityLevel.LOW
    if score <= cfg.severity_medium_max:
        return SeverityLevel.MEDIUM
    if score <= cfg.severity_high_max:
        return SeverityLevel.HIGH
    return SeverityLevel.CRITICAL


def calculate_severity_score(
    *,
    obligation_type: ObligationType | str,
    overall_status: FindingStatus | str,
    covered_count: int = 0,
    partial_count: int = 0,
    missing_count: int = 0,
    unclear_count: int = 0,
    deadline_type: DeadlineType | str = DeadlineType.NOT_SPECIFIED,
    deadline_date: str | None = None,
    reference_date: date | None = None,
    citation_status: CitationStatus | str = CitationStatus.EXACT_MATCH,
    evidence_statuses: list[EvidenceVerificationStatus | str] | None = None,
    has_contradiction: bool = False,
    settings: Settings | None = None,
) -> SeverityAssessment:
    """Deterministically calculate gap severity score and classification using Python rules."""
    cfg = settings or get_settings()
    eff_type = ObligationType(obligation_type)
    eff_status = FindingStatus(overall_status)
    eff_deadline_type = DeadlineType(deadline_type)
    eff_citation = CitationStatus(citation_status)

    # Guard: Fully covered or explicitly Not Applicable obligations must never be inflated
    # into medium/high gap severity merely because the source obligation is Mandatory.
    if eff_status in {FindingStatus.COMPLIANT, FindingStatus.NOT_APPLICABLE}:
        breakdown = {
            "obligation_type": 0,
            "coverage_gap": 0,
            "deadline_urgency": 0,
            "source_reliability": 0,
            "evidence_quality": 0,
        }
        return SeverityAssessment(
            severity=SeverityLevel.LOW,
            severity_score=0,
            score_breakdown=breakdown,
            rationale=(
                f"Severity=Low (0/100): Overall finding status is '{eff_status.value}'; "
                "no documented policy gap exists for this requirement (note: documented coverage does "
                "not establish operational effectiveness)."
            ),
        )

    type_pts = OBLIGATION_TYPE_SCORES.get(eff_type, 10)
    gap_tier, gap_pts, gap_note = _classify_coverage_gap_tier(
        overall_status=eff_status,
        covered_count=covered_count,
        partial_count=partial_count,
        missing_count=missing_count,
        unclear_count=unclear_count,
        contradiction_count=1 if has_contradiction else 0,
    )

    deadline_pts, deadline_note = _score_deadline_urgency(
        deadline_type=eff_deadline_type,
        deadline_date=deadline_date,
        reference_date=reference_date,
        overall_status=eff_status,
    )

    # Unverified/missing regulatory citations MUST NOT artificially inflate severity; escalate review priority instead.
    if eff_citation == CitationStatus.PROBABLE_MATCH:
        citation_pts = 5
        citation_note = "Probable regulatory citation (+5); requires review confirmation."
    elif eff_citation in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        citation_pts = 0
        citation_note = (
            f"Regulatory citation status is '{eff_citation.value}' (+0 to severity; "
            "escalated via review priority rather than fabricating gap severity)."
        )
    else:
        citation_pts = 0
        citation_note = "Exact regulatory citation (+0)."

    # Evidence quality: conflicting verified evidence adds +10 (applied once even if multiple contradictions exist);
    # probable evidence adds +5; unverified evidence adds +0 (escalates review priority instead).
    parsed_ev_statuses = [EvidenceVerificationStatus(s) for s in (evidence_statuses or [])]
    if has_contradiction:
        evidence_pts = 10
        evidence_note = "Material policy contradiction detected (+10; review escalation applied)."
    elif EvidenceVerificationStatus.PROBABLE_MATCH in parsed_ev_statuses:
        evidence_pts = 5
        evidence_note = "Supporting policy quotation is a probable match (+5; review escalation applied)."
    elif EvidenceVerificationStatus.UNVERIFIED in parsed_ev_statuses:
        evidence_pts = 0
        evidence_note = "Unverified policy quotation (+0 to severity; escalated via review priority)."
    else:
        evidence_pts = 0
        evidence_note = "Verified or absence-noted evidence (+0)."

    raw_total = type_pts + gap_pts + deadline_pts + citation_pts + evidence_pts
    total_score = max(0, min(100, raw_total))
    severity_level = map_score_to_severity(total_score, settings=cfg)

    breakdown = {
        "obligation_type": type_pts,
        "coverage_gap": gap_pts,
        "deadline_urgency": deadline_pts,
        "source_reliability": citation_pts,
        "evidence_quality": evidence_pts,
    }
    rationale = (
        f"Severity={severity_level.value} ({total_score}/100) [thresholds: "
        f"0-{cfg.severity_low_max}=Low, {cfg.severity_low_max + 1}-{cfg.severity_medium_max}=Medium, "
        f"{cfg.severity_medium_max + 1}-{cfg.severity_high_max}=High, {cfg.severity_high_max + 1}+=Critical]. "
        f"Factors: obligation_type({eff_type.value})=+{type_pts}; "
        f"coverage_gap({gap_tier})=+{gap_pts} ({gap_note}); "
        f"deadline_urgency=+{deadline_pts} ({deadline_note}); "
        f"source_reliability=+{citation_pts} ({citation_note}); "
        f"evidence_quality=+{evidence_pts} ({evidence_note})."
    )
    return SeverityAssessment(
        severity=severity_level,
        severity_score=total_score,
        score_breakdown=breakdown,
        rationale=rationale,
    )


def score_and_prioritize_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Score and prioritize a list of finding dicts deterministically (Stage 1 boundary helper)."""
    from core.review_priority import calculate_review_priority

    scored: list[dict[str, Any]] = []
    for item in findings:
        sev = calculate_severity_score(
            obligation_type=item.get("obligation_type", ObligationType.MANDATORY),
            overall_status=item.get("status", FindingStatus.MANUAL_CHECK),
            covered_count=int(item.get("covered_count", 0)),
            partial_count=int(item.get("partial_count", 0)),
            missing_count=int(item.get("missing_count", 0)),
            unclear_count=int(item.get("unclear_count", 0)),
            deadline_type=item.get("deadline_type", DeadlineType.NOT_SPECIFIED),
            deadline_date=item.get("deadline_date"),
            reference_date=item.get("reference_date"),
            citation_status=item.get("citation_status", CitationStatus.EXACT_MATCH),
            evidence_statuses=item.get("evidence_statuses"),
            has_contradiction=bool(item.get("has_contradiction", False)),
        )
        prio = calculate_review_priority(
            citation_status=item.get("citation_status", CitationStatus.EXACT_MATCH),
            evidence_statuses=item.get("evidence_statuses"),
            applicability_status=item.get("applicability_status"),
            has_contradiction=bool(item.get("has_contradiction", False)),
            ambiguity_flag=bool(item.get("ambiguity_flag", False)),
            has_unclear_components=int(item.get("unclear_count", 0)) > 0,
            mapping_incomplete=bool(item.get("mapping_incomplete", False)),
            severity=sev.severity,
        )
        enriched = dict(item)
        enriched.update(
            {
                "severity": sev.severity.value,
                "severity_score": sev.severity_score,
                "severity_rationale": sev.rationale,
                "review_priority": prio.priority_score,
                "review_priority_level": prio.priority_level.value,
                "priority_rationale": prio.rationale,
            }
        )
        scored.append(enriched)
    return scored
