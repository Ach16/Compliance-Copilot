"""Stage 5 unit tests for deterministic obligation deduplication and idempotency."""

from __future__ import annotations

from core.obligation_deduplicator import check_duplicate_obligation
from database.schemas import (
    ApplicabilityStatus,
    CitationStatus,
    DeadlineType,
    ObligationRecord,
    ObligationType,
    generate_uuid,
)


def _make_record(
    *,
    clause_id: str,
    requirement: str,
    source_quote: str,
    obligation_type: ObligationType = ObligationType.MANDATORY,
    applicable_entity: str | None = "Banks",
    deadline_text: str | None = "annually",
    deadline_type: DeadlineType = DeadlineType.RECURRING,
    applicability_conditions: str | None = None,
) -> ObligationRecord:
    return ObligationRecord(
        id=generate_uuid(),
        clause_id=clause_id,
        requirement=requirement,
        obligation_type=obligation_type,
        applicable_entity=applicable_entity,
        applicability_conditions=applicability_conditions,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        deadline_text=deadline_text,
        deadline_type=deadline_type,
        source_quote=source_quote,
        citation_status=CitationStatus.EXACT_MATCH,
        ambiguity_flag=False,
        extraction_version="stage5_v1",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def test_exact_idempotent_rerun_is_detected() -> None:
    """Identical document, clause, quote, requirement, and version flag as exact idempotent."""
    doc_id = generate_uuid()
    clause_id = generate_uuid()
    existing = _make_record(
        clause_id=clause_id,
        requirement="Review information security policy annually.",
        source_quote="Entities shall review the policy annually.",
    )

    decision = check_duplicate_obligation(
        document_id=doc_id,
        clause_id=clause_id,
        requirement="Review information security policy annually.",
        source_quote="Entities shall review the policy annually.",
        obligation_type=ObligationType.MANDATORY,
        applicable_entity="Banks",
        existing_obligations=[existing],
    )
    assert decision.is_exact_idempotent is True


def test_similar_cross_clause_obligation_is_flagged_as_potential_duplicate() -> None:
    """Overlapping requirement across another clause flags duplicate_flag without dropping."""
    doc_id = generate_uuid()
    clause_a = generate_uuid()
    clause_b = generate_uuid()
    existing = _make_record(
        clause_id=clause_a,
        requirement="Establish a board-approved information security policy and review it annually.",
        source_quote="Clause 4.1 quote.",
    )

    decision = check_duplicate_obligation(
        document_id=doc_id,
        clause_id=clause_b,
        requirement="Establish a board-approved information security policy and review it annually.",
        source_quote="Clause 9.4 repeated quote.",
        obligation_type=ObligationType.MANDATORY,
        applicable_entity="Banks",
        deadline_text="annually",
        deadline_type=DeadlineType.RECURRING,
        existing_obligations=[existing],
        similarity_threshold=90.0,
    )
    assert decision.is_exact_idempotent is False
    assert decision.duplicate_flag is True
    assert decision.duplicate_of == existing.id


def test_different_deadlines_or_entities_prevent_false_duplicate_merge() -> None:
    """Obligations with different deadlines, conditions, or entity types remain distinct."""
    doc_id = generate_uuid()
    clause_a = generate_uuid()
    clause_b = generate_uuid()
    existing = _make_record(
        clause_id=clause_a,
        requirement="Submit incident report to regulator.",
        source_quote="Banks shall report incidents within 6 hours.",
        applicable_entity="Banks",
        deadline_text="within 6 hours",
        deadline_type=DeadlineType.RELATIVE,
    )

    # Different deadline -> distinct obligation
    diff_deadline = check_duplicate_obligation(
        document_id=doc_id,
        clause_id=clause_b,
        requirement="Submit incident report to regulator.",
        source_quote="Banks shall report incidents within 30 days.",
        obligation_type=ObligationType.MANDATORY,
        applicable_entity="Banks",
        deadline_text="within 30 days",
        deadline_type=DeadlineType.RELATIVE,
        existing_obligations=[existing],
    )
    assert diff_deadline.duplicate_flag is False

    # Different entity -> distinct obligation
    diff_entity = check_duplicate_obligation(
        document_id=doc_id,
        clause_id=clause_b,
        requirement="Submit incident report to regulator.",
        source_quote="NBFCs shall report incidents within 6 hours.",
        obligation_type=ObligationType.MANDATORY,
        applicable_entity="NBFCs",
        deadline_text="within 6 hours",
        deadline_type=DeadlineType.RELATIVE,
        existing_obligations=[existing],
    )
    assert diff_entity.duplicate_flag is False
