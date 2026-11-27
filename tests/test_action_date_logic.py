"""Tests for Stage 8 deterministic due-date calculation rules."""

from __future__ import annotations

from datetime import date

from config.settings import PROJECT_ROOT, load_settings
from core.actions import calculate_action_due_date
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    DeadlineType,
    ObligationRecord,
    ObligationType,
)
from utils.date_utils import utc_now_iso


def _obl(
    *,
    deadline_type: DeadlineType,
    deadline_date: str | None = None,
    deadline_text: str | None = None,
) -> ObligationRecord:
    now = utc_now_iso()
    return ObligationRecord(
        id="00000000-0000-4000-8000-000000000010",
        clause_id="00000000-0000-4000-8000-000000000020",
        requirement="Submit security compliance certificate.",
        obligation_type=ObligationType.REPORTING,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        deadline_type=deadline_type,
        deadline_date=deadline_date,
        deadline_text=deadline_text,
        source_quote="Submit security compliance certificate.",
        citation_status=CitationStatus.EXACT_MATCH,
        ambiguity_flag=False,
        created_at=now,
        updated_at=now,
    )


def test_fixed_date_future_past_missing_and_invalid() -> None:
    future_res = calculate_action_due_date(
        _obl(deadline_type=DeadlineType.FIXED_DATE, deadline_date="2027-06-30"),
        reference_date=date(2027, 1, 15),
    )
    assert future_res.regulatory_deadline == "2027-06-30"
    assert future_res.suggested_due_date == "2027-06-30"
    assert future_res.is_overdue is False

    overdue_res = calculate_action_due_date(
        _obl(deadline_type=DeadlineType.FIXED_DATE, deadline_date="2026-01-15"),
        reference_date=date(2026, 3, 1),
    )
    assert overdue_res.regulatory_deadline == "2026-01-15"
    assert overdue_res.suggested_due_date is None
    assert overdue_res.is_overdue is True
    assert "OVERDUE_REGULATORY_DEADLINE" in overdue_res.due_date_basis

    invalid_res = calculate_action_due_date(
        _obl(deadline_type=DeadlineType.FIXED_DATE, deadline_date="not-a-date"),
        reference_date=date(2026, 3, 1),
    )
    assert invalid_res.regulatory_deadline is None
    assert invalid_res.suggested_due_date is None

    no_ref_res = calculate_action_due_date(
        _obl(deadline_type=DeadlineType.FIXED_DATE, deadline_date="2027-06-30"),
        reference_date=None,
    )
    assert no_ref_res.regulatory_deadline == "2027-06-30"
    assert no_ref_res.suggested_due_date == "2027-06-30"
    assert no_ref_res.warning is not None


def test_relative_deadline_with_and_without_reference_event() -> None:
    rel_obl = _obl(deadline_type=DeadlineType.RELATIVE, deadline_text="within 30 days of circular date")

    no_event = calculate_action_due_date(rel_obl, reference_event_date=None)
    assert no_event.suggested_due_date is None
    assert no_event.regulatory_deadline is None
    assert "REFERENCE_EVENT_REQUIRED" in no_event.due_date_basis

    with_event = calculate_action_due_date(rel_obl, reference_event_date=date(2026, 5, 1))
    assert with_event.regulatory_deadline == "2026-05-31"
    assert with_event.suggested_due_date == "2026-05-31"


def test_no_explicit_deadline_with_and_without_internal_sla() -> None:
    none_obl = _obl(deadline_type=DeadlineType.NOT_SPECIFIED)
    settings_no_sla = load_settings(env_file=PROJECT_ROOT / ".env.nonexistent")

    no_sla_res = calculate_action_due_date(
        none_obl, reference_date=date(2026, 4, 1), settings=settings_no_sla
    )
    assert no_sla_res.regulatory_deadline is None
    assert no_sla_res.suggested_due_date is None
    assert "NO_EXPLICIT_REGULATORY_DEADLINE" in no_sla_res.due_date_basis

    with_sla_res = calculate_action_due_date(
        none_obl, reference_date=date(2026, 4, 1), internal_sla_days=45, settings=settings_no_sla
    )
    assert with_sla_res.regulatory_deadline is None
    assert with_sla_res.suggested_due_date == "2026-05-16"
    assert "INTERNAL_TARGET_SLA" in with_sla_res.due_date_basis
