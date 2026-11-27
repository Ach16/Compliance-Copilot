"""Tests for deterministic, explainable Stage 7 severity scoring rules."""

from __future__ import annotations

from datetime import date

from config.settings import PROJECT_ROOT, load_settings
from core.scoring import calculate_severity_score, map_score_to_severity
from database.schemas import (
    CitationStatus,
    DeadlineType,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationType,
    SeverityLevel,
)


def test_mandatory_full_coverage_never_scores_high_gap() -> None:
    res = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.COMPLIANT,
        covered_count=3,
    )
    assert res.severity == SeverityLevel.LOW
    assert res.severity_score == 0


def test_mandatory_partial_major_missing_and_prohibition_scoring() -> None:
    partial = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.PARTIAL,
        covered_count=1,
        partial_count=0,
        missing_count=1,
    )
    # Mandatory (+20) + PARTIAL_MAJOR (+20) = 40 -> HIGH
    assert partial.severity_score == 40
    assert partial.severity == SeverityLevel.HIGH

    major_gap = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.NON_COMPLIANT,
        missing_count=2,
    )
    # Mandatory (+20) + ALL_MISSING (+30) = 50 -> HIGH
    assert major_gap.severity_score == 50
    assert major_gap.severity == SeverityLevel.HIGH

    prohibition_gap = calculate_severity_score(
        obligation_type=ObligationType.PROHIBITION,
        overall_status=FindingStatus.NON_COMPLIANT,
        missing_count=1,
        has_contradiction=True,
    )
    # Prohibition (+25) + ALL_MISSING (+30) + contradiction (+10) = 65 -> CRITICAL
    assert prohibition_gap.severity_score == 65
    assert prohibition_gap.severity == SeverityLevel.CRITICAL


def test_advisory_and_deadline_scoring_rules() -> None:
    advisory = calculate_severity_score(
        obligation_type=ObligationType.ADVISORY,
        overall_status=FindingStatus.PARTIAL,
        covered_count=1,
        partial_count=1,
    )
    # Advisory (+5) + MINOR_INCOMPLETE (+10) = 15 -> LOW
    assert advisory.severity_score == 15
    assert advisory.severity == SeverityLevel.LOW

    overdue = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.NON_COMPLIANT,
        missing_count=1,
        deadline_type=DeadlineType.FIXED_DATE,
        deadline_date="2026-01-01",
        reference_date=date(2026, 2, 1),
    )
    # +20 (Mandatory) +30 (ALL_MISSING) +20 (Overdue) = 70 -> CRITICAL
    assert overdue.severity_score == 70
    assert overdue.severity == SeverityLevel.CRITICAL

    # Relative deadline without reference date does NOT fabricate overdue urgency
    relative_no_ref = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.NON_COMPLIANT,
        missing_count=1,
        deadline_type=DeadlineType.RELATIVE,
        deadline_date=None,
        reference_date=date(2026, 2, 1),
    )
    assert relative_no_ref.score_breakdown["deadline_urgency"] == 0
    assert relative_no_ref.severity_score == 50


def test_unverified_citation_does_not_inflate_severity_and_determinism() -> None:
    base = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.MANUAL_CHECK,
        unclear_count=1,
        citation_status=CitationStatus.EXACT_MATCH,
    )
    unverified = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.MANUAL_CHECK,
        unclear_count=1,
        citation_status=CitationStatus.UNVERIFIED,
    )
    assert unverified.score_breakdown["source_reliability"] == 0
    assert unverified.severity_score == base.severity_score

    # Repeated invocation with identical inputs produces identical output
    again = calculate_severity_score(
        obligation_type=ObligationType.MANDATORY,
        overall_status=FindingStatus.MANUAL_CHECK,
        unclear_count=1,
        citation_status=CitationStatus.UNVERIFIED,
    )
    assert unverified == again


def test_severity_boundary_mapping() -> None:
    settings = load_settings(env_file=PROJECT_ROOT / ".env.nonexistent")
    assert map_score_to_severity(0, settings=settings) == SeverityLevel.LOW
    assert map_score_to_severity(19, settings=settings) == SeverityLevel.LOW
    assert map_score_to_severity(20, settings=settings) == SeverityLevel.MEDIUM
    assert map_score_to_severity(39, settings=settings) == SeverityLevel.MEDIUM
    assert map_score_to_severity(40, settings=settings) == SeverityLevel.HIGH
    assert map_score_to_severity(59, settings=settings) == SeverityLevel.HIGH
    assert map_score_to_severity(60, settings=settings) == SeverityLevel.CRITICAL
