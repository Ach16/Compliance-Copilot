"""Stage 5 unit tests for ExtractedObligation and ObligationExtractionResponse Pydantic models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai.models import ExtractedObligation, ObligationExtractionResponse
from database.schemas import ApplicabilityStatus, DeadlineType, ObligationType


def test_valid_obligation_and_multiple_obligations_response() -> None:
    """Valid obligations parse cleanly while preserving verbatim source_quote."""
    raw_quote = "Every regulated entity   shall review its policy annually."
    obl1 = ExtractedObligation(
        requirement="Review information security policy at least annually.",
        obligation_type=ObligationType.MANDATORY,
        regulatory_action="Review policy annually",
        applicable_entity="Regulated Entities",
        applicability_scope=ApplicabilityStatus.EXPLICIT,
        deadline_text="at least annually",
        deadline_type=DeadlineType.RECURRING,
        responsible_function="Information Security",
        source_quote=raw_quote,
        source_clause_number="4.1",
    )
    obl2 = ExtractedObligation(
        requirement="Submit breach notification within 6 hours.",
        obligation_type="Reporting",  # type: ignore[arg-type]
        regulatory_action="Notify regulator of security incident",
        deadline_text="within 6 hours",
        deadline_type=DeadlineType.RELATIVE,
        source_quote="All incidents shall be reported within 6 hours.",
        ambiguity_flag=True,
        ambiguity_reason="Triggering severity threshold is referenced in Annex II.",
    )
    batch = ObligationExtractionResponse(obligations=[obl1, obl2])
    assert len(batch.obligations) == 2
    assert batch.obligations[0].source_quote == raw_quote
    assert batch.obligations[1].ambiguity_flag is True


@pytest.mark.parametrize(
    ("overrides", "err_match"),
    [
        ({"requirement": None}, "requirement"),
        ({"requirement": "   "}, "requirement"),
        ({"obligation_type": "InvalidType"}, "obligation_type"),
        ({"deadline_date": "31-03-2027"}, "deadline_date"),
        ({"source_quote": None}, "source_quote"),
        ({"source_quote": "   "}, "source_quote"),
        ({"citation_status": "Exact Match"}, "Extra inputs are not permitted"),
        ({"approved": True}, "Extra inputs are not permitted"),
    ],
)
def test_invalid_extracted_obligation_rejected(
    overrides: dict[str, object], err_match: str
) -> None:
    """Missing/empty fields, bad dates/enums, missing quote, and extra status fields fail."""
    base: dict[str, object] = {
        "requirement": "Maintain customer due diligence records.",
        "obligation_type": "Mandatory",
        "regulatory_action": "Maintain KYC records",
        "source_quote": "Entities shall maintain CDD records.",
    }
    base.update(overrides)
    if overrides.get("requirement") is None:
        base.pop("requirement")
    if overrides.get("source_quote") is None:
        base.pop("source_quote")

    with pytest.raises(ValidationError) as exc_info:
        ExtractedObligation.model_validate(base)
    assert err_match.lower() in str(exc_info.value).lower()
