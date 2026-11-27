"""Contextual regulatory obligation classification via centralized Gemini LLM service."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.llm import LLMService, get_llm_service
from database.schemas import ObligationType
from utils.exceptions import LLMProviderError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.obligation_classifier")

PERMITTED_CLASSIFICATIONS: tuple[ObligationType, ...] = (
    ObligationType.MANDATORY,
    ObligationType.ADVISORY,
    ObligationType.PROHIBITION,
    ObligationType.CONDITIONAL,
    ObligationType.REPORTING,
    ObligationType.PROCEDURAL,
    ObligationType.NON_ACTIONABLE,
    ObligationType.AMBIGUOUS,
)


class _LLMClassificationPayload(BaseModel):
    """Strict schema expected from Gemini when classifying a single regulatory statement."""

    model_config = ConfigDict(extra="forbid")

    obligation_type: ObligationType
    supporting_quote: str = Field(min_length=1, max_length=3000)
    ambiguity_flag: bool = False
    ambiguity_reason: str | None = Field(default=None, max_length=1000)
    rationale: str = Field(min_length=1, max_length=1000)

    @field_validator("supporting_quote")
    @classmethod
    def _check_quote_non_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("supporting_quote must not be empty.")
        return value


class ObligationClassificationResult(BaseModel):
    """Validated classification output preserving the supporting regulatory source wording."""

    obligation_type: ObligationType
    supporting_quote: str
    ambiguity_flag: bool = False
    ambiguity_reason: str | None = None
    rationale: str


def validate_obligation_classification(raw_classification: str | ObligationType) -> ObligationType:
    """Validate and normalize a classification label against the 8 permitted types."""
    try:
        resolved = ObligationType(raw_classification)
    except ValueError as exc:
        raise ValidationError(
            f"Unsupported obligation classification '{raw_classification}'. "
            f"Permitted values: {[t.value for t in PERMITTED_CLASSIFICATIONS]}"
        ) from exc
    if resolved not in PERMITTED_CLASSIFICATIONS:
        raise ValidationError(f"Classification '{resolved}' is not permitted.")
    return resolved


def classify_regulatory_statement(
    statement_text: str,
    *,
    clause_number: str | None = None,
    llm_service: LLMService | None = None,
) -> ObligationClassificationResult:
    """Classify a regulatory statement contextually using Gemini via the centralized LLMService."""
    if not statement_text or not statement_text.strip():
        raise ValidationError("statement_text must not be empty.")

    service = llm_service or get_llm_service()
    clause_label = clause_number or "Unspecified"
    prompt = (
        "Classify the following regulatory statement based strictly on its wording and legal context.\n"
        "Do not rely blindly on single keywords (e.g., 'may' can grant permission rather than advise; "
        "'shall' inside recitals may be descriptive).\n"
        "Permitted obligation_type values:\n"
        "- Mandatory\n"
        "- Advisory\n"
        "- Prohibition\n"
        "- Conditional\n"
        "- Reporting\n"
        "- Procedural\n"
        "- Non-Actionable\n"
        "- Ambiguous\n\n"
        f"Clause Number: {clause_label}\n"
        f"Statement:\n{statement_text}\n\n"
        "Return JSON with keys: obligation_type, supporting_quote (exact verbatim substring), "
        "ambiguity_flag, ambiguity_reason, rationale."
    )

    response = service.generate_structured(prompt, _LLMClassificationPayload)
    if not response.success or response.parsed_data is None:
        raise LLMProviderError(
            response.error or "Failed to classify regulatory statement via LLM."
        )

    payload = response.parsed_data
    validated_type = validate_obligation_classification(payload.obligation_type)
    logger.debug(
        "Classified statement (clause=%s) as '%s' (ambiguous=%s).",
        clause_label,
        validated_type.value,
        payload.ambiguity_flag,
    )
    return ObligationClassificationResult(
        obligation_type=validated_type,
        supporting_quote=payload.supporting_quote,
        ambiguity_flag=payload.ambiguity_flag,
        ambiguity_reason=payload.ambiguity_reason,
        rationale=payload.rationale,
    )
