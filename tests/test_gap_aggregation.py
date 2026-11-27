"""Tests for deterministic Python coverage aggregation rules (Stage 7)."""

from __future__ import annotations

from ai.models import ComponentCoverageStatus, RequirementComponent
from core.gap import aggregate_gap_status
from database.schemas import ApplicabilityStatus, CitationStatus, FindingStatus


def _comp(cid: str, status: ComponentCoverageStatus, ev_ids: list[str] | None = None) -> RequirementComponent:
    return RequirementComponent(
        component_id=cid,
        requirement_text=f"Requirement {cid}",
        component_type="CORE_REQUIREMENT",
        coverage_status=status,
        supporting_evidence_ids=ev_ids if ev_ids is not None else (["EV-1"] if status == ComponentCoverageStatus.COVERED else []),
        reasoning=f"Evaluated {cid}.",
    )


def test_all_covered_yields_compliant() -> None:
    status, _ = aggregate_gap_status(
        components=[
            _comp("COMP-1", ComponentCoverageStatus.COVERED, ["EV-1"]),
            _comp("COMP-2", ComponentCoverageStatus.COVERED, ["EV-2"]),
        ],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert status == FindingStatus.COMPLIANT


def test_one_missing_or_multiple_partial_yields_partial() -> None:
    one_missing, _ = aggregate_gap_status(
        components=[
            _comp("COMP-1", ComponentCoverageStatus.COVERED, ["EV-1"]),
            _comp("COMP-2", ComponentCoverageStatus.NOT_COVERED),
        ],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert one_missing == FindingStatus.PARTIAL

    multi_partial, _ = aggregate_gap_status(
        components=[
            _comp("COMP-1", ComponentCoverageStatus.PARTIALLY_COVERED, ["EV-1"]),
            _comp("COMP-2", ComponentCoverageStatus.PARTIALLY_COVERED, ["EV-2"]),
        ],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert multi_partial == FindingStatus.PARTIAL


def test_all_missing_yields_non_compliant_and_empty_repo_respects_completeness() -> None:
    all_missing, _ = aggregate_gap_status(
        components=[
            _comp("COMP-1", ComponentCoverageStatus.NOT_COVERED),
            _comp("COMP-2", ComponentCoverageStatus.NOT_COVERED),
        ],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert all_missing == FindingStatus.NON_COMPLIANT

    incomplete_repo, _ = aggregate_gap_status(
        components=[_comp("COMP-1", ComponentCoverageStatus.UNCLEAR)],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=False,
        has_retrieved_evidence=False,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert incomplete_repo == FindingStatus.MANUAL_CHECK

    complete_repo, _ = aggregate_gap_status(
        components=[_comp("COMP-1", ComponentCoverageStatus.NOT_COVERED)],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=False,
        has_retrieved_evidence=False,
        repository_complete=True,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert complete_repo == FindingStatus.NO_POLICY


def test_mixed_covered_and_unclear_unverified_and_explicit_not_applicable() -> None:
    mixed_unclear, _ = aggregate_gap_status(
        components=[
            _comp("COMP-1", ComponentCoverageStatus.COVERED, ["EV-1"]),
            _comp("COMP-2", ComponentCoverageStatus.UNCLEAR),
        ],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert mixed_unclear == FindingStatus.MANUAL_CHECK

    # Gemini alone CANNOT make an obligation NOT_APPLICABLE when explicit_not_applicable=False
    llm_attempted_na, _ = aggregate_gap_status(
        components=[_comp("COMP-1", ComponentCoverageStatus.NOT_APPLICABLE)],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=False,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=False,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert llm_attempted_na == FindingStatus.MANUAL_CHECK

    explicit_na, _ = aggregate_gap_status(
        components=[_comp("COMP-1", ComponentCoverageStatus.NOT_APPLICABLE)],
        citation_status=CitationStatus.EXACT_MATCH,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        explicit_not_applicable=True,
        has_policies_in_repo=True,
        has_retrieved_evidence=True,
        repository_complete=True,
        has_unsupported_evidence_ref=False,
        has_unverified_policy_evidence=False,
        contradictions=[],
        ambiguity_flag=False,
    )
    assert explicit_na == FindingStatus.NOT_APPLICABLE
