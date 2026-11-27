"""Tests for independent Stage 7 review priority calculation."""

from __future__ import annotations

from core.review_priority import calculate_review_priority
from core.scoring import calculate_severity_score
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationType,
    ReviewPriorityLevel,
    SeverityLevel,
)


def test_review_priority_triggers_and_thresholds() -> None:
    unverified_cit = calculate_review_priority(
        citation_status=CitationStatus.UNVERIFIED,
        severity=SeverityLevel.LOW,
    )
    assert unverified_cit.priority_factors["unverified_regulatory_citation"] == 3
    assert unverified_cit.priority_level == ReviewPriorityLevel.NORMAL

    urgent_combo = calculate_review_priority(
        citation_status=CitationStatus.UNVERIFIED,
        evidence_statuses=[EvidenceVerificationStatus.UNVERIFIED],
        applicability_status=ApplicabilityStatus.UNKNOWN,
        has_contradiction=True,
        ambiguity_flag=True,
        mapping_incomplete=True,
        severity=SeverityLevel.CRITICAL,
    )
    # 3 + 3 + 2 + 2 + 2 + 2 + 2 = 16 -> URGENT
    assert urgent_combo.priority_score == 16
    assert urgent_combo.priority_level == ReviewPriorityLevel.URGENT

    clean_low = calculate_review_priority(
        citation_status=CitationStatus.EXACT_MATCH,
        evidence_statuses=[EvidenceVerificationStatus.EXACT_MATCH],
        applicability_status=ApplicabilityStatus.EXPLICIT,
        severity=SeverityLevel.LOW,
    )
    assert clean_low.priority_score == 0
    assert clean_low.priority_level == ReviewPriorityLevel.LOW


def test_review_priority_is_independent_from_severity_score() -> None:
    sev = calculate_severity_score(
        obligation_type=ObligationType.ADVISORY,
        overall_status=FindingStatus.MANUAL_CHECK,
        unclear_count=1,
        citation_status=CitationStatus.UNVERIFIED,
    )
    # Severity stays LOW (5 + 10 = 15), even with unverified citation
    assert sev.severity == SeverityLevel.LOW
    assert sev.severity_score == 15

    # Meanwhile review priority escalates cleanly without touching sev.severity_score
    prio = calculate_review_priority(
        citation_status=CitationStatus.UNVERIFIED,
        evidence_statuses=[EvidenceVerificationStatus.UNVERIFIED],
        applicability_status=ApplicabilityStatus.UNKNOWN,
        has_unclear_components=True,
        severity=sev.severity,
    )
    assert prio.priority_score >= 8
    assert prio.priority_level == ReviewPriorityLevel.URGENT
    assert sev.severity_score == 15
