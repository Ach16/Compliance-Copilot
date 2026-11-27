"""Tests for Stage 7 deterministic obligation requirement decomposition."""

from __future__ import annotations

from core.gap import decompose_obligation_requirements
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    ObligationRecord,
    ObligationType,
)
from utils.date_utils import utc_now_iso


def _make_obligation(
    *,
    requirement: str,
    obligation_type: ObligationType = ObligationType.MANDATORY,
    applicability_conditions: str | None = None,
    ambiguity_flag: bool = False,
) -> ObligationRecord:
    now = utc_now_iso()
    return ObligationRecord(
        id="00000000-0000-4000-8000-000000000001",
        clause_id="00000000-0000-4000-8000-000000000002",
        requirement=requirement,
        obligation_type=obligation_type,
        applicability_conditions=applicability_conditions,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        source_quote=requirement,
        citation_status=CitationStatus.EXACT_MATCH,
        ambiguity_flag=ambiguity_flag,
        created_at=now,
        updated_at=now,
    )


def test_single_simple_requirement() -> None:
    obl = _make_obligation(
        requirement="Every bank shall appoint a Chief Information Security Officer."
    )
    comps = decompose_obligation_requirements(obl)
    assert len(comps) == 1
    assert comps[0]["component_id"] == "COMP-1"
    assert comps[0]["component_type"] == "CORE_REQUIREMENT"


def test_multiple_and_compound_requirements_with_board_approval() -> None:
    obl = _make_obligation(
        requirement=(
            "Every regulated entity shall establish a board-approved information security policy, "
            "review it annually, and maintain documented evidence of each review."
        )
    )
    comps = decompose_obligation_requirements(obl)
    types = {c["component_type"] for c in comps}
    assert len(comps) >= 4
    assert "TIMING_FREQUENCY" in types
    assert "RECORD_KEEPING" in types
    assert "APPROVAL_GOVERNANCE" in types


def test_semicolon_and_lettered_subclauses() -> None:
    obl = _make_obligation(
        requirement=(
            "(a) Encrypt customer data at rest; "
            "(b) Enforce MFA for privileged access; and "
            "(c) Report material breaches within 6 hours."
        )
    )
    comps = decompose_obligation_requirements(obl)
    assert len(comps) == 3
    assert any(c["component_type"] == "REPORTING" for c in comps)


def test_conditional_prohibition_and_ambiguous_obligations() -> None:
    cond_obl = _make_obligation(
        requirement="Banks shall obtain prior regulatory approval before outsourcing core payment processing.",
        obligation_type=ObligationType.CONDITIONAL,
        applicability_conditions="Where total outsourced transaction volume exceeds 10%.",
    )
    cond_comps = decompose_obligation_requirements(cond_obl)
    assert any(c["component_type"] == "APPLICABILITY_CONDITION" for c in cond_comps)

    proh_obl = _make_obligation(
        requirement="Regulated entities shall not store plain-text customer authentication credentials.",
        obligation_type=ObligationType.PROHIBITION,
    )
    proh_comps = decompose_obligation_requirements(proh_obl)
    assert len(proh_comps) == 1
    assert proh_comps[0]["component_type"] == "PROHIBITION"

    amb_obl = _make_obligation(
        requirement="Maintain appropriate controls as applicable.",
        obligation_type=ObligationType.AMBIGUOUS,
        ambiguity_flag=True,
    )
    amb_comps = decompose_obligation_requirements(amb_obl)
    assert len(amb_comps) == 1
