"""Standardized Pydantic response, health-status, and extraction models for the LLM layer."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from database.schemas import (
    ActionGenerationStatus,
    AmendmentGenerationStatus,
    ApplicabilityStatus,
    CoverageStatus,
    DeadlineType,
    ObligationType,
    PolicyAmendmentType,
    RemediationType,
)

TModel = TypeVar("TModel", bound=BaseModel)


class LLMUsageMetadata(BaseModel):
    """Token accounting returned by an LLM provider when available."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMResponse(BaseModel):
    """Consistent response structure for unstructured LLM calls."""

    success: bool
    content: str | None = None
    provider: str
    model: str
    error: str | None = None
    error_type: str | None = None
    usage_metadata: LLMUsageMetadata | None = None
    execution_time: float = Field(default=0.0, ge=0.0)
    cached: bool = False


class StructuredLLMResponse(BaseModel, Generic[TModel]):
    """Consistent response structure for Pydantic-validated JSON LLM calls."""

    success: bool
    parsed_data: TModel | None = None
    raw_response: str | None = None
    validation_errors: list[str] = Field(default_factory=list)
    error: str | None = None
    error_type: str | None = None
    provider: str
    model: str
    usage_metadata: LLMUsageMetadata | None = None
    execution_time: float = Field(default=0.0, ge=0.0)
    cached: bool = False


class LLMServiceHealth(BaseModel):
    """Non-sensitive runtime availability and configuration status for the LLM service."""

    provider: str
    provider_configured: bool
    api_key_configured: bool
    client_initialized: bool
    model: str
    llm_enabled: bool
    available: bool
    status_message: str
    last_error: str | None = None


class ExtractedObligation(BaseModel):
    """Structured regulatory obligation returned by Gemini prior to Python citation verification.

    Strictly forbids LLM-supplied `citation_status`, `approved`, or unsupported confidence fields.
    """

    model_config = ConfigDict(extra="forbid")

    requirement: str = Field(min_length=1, max_length=2000)
    obligation_type: ObligationType
    regulatory_action: str = Field(min_length=1, max_length=1000)
    applicable_entity: str | None = Field(default=None, max_length=500)
    applicability_conditions: str | None = Field(default=None, max_length=2000)
    applicability_scope: ApplicabilityStatus = ApplicabilityStatus.UNKNOWN
    deadline_text: str | None = Field(default=None, max_length=500)
    deadline_date: str | None = None
    deadline_type: DeadlineType = DeadlineType.NOT_SPECIFIED
    responsible_function: str | None = Field(default=None, max_length=300)
    source_quote: str = Field(min_length=1, max_length=5000)
    source_clause_id: str | None = Field(default=None, max_length=100)
    source_clause_number: str | None = Field(default=None, max_length=100)
    ambiguity_flag: bool = False
    ambiguity_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("requirement", "regulatory_action")
    @classmethod
    def _validate_non_blank_stripped(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace-only.")
        return cleaned

    @field_validator("source_quote")
    @classmethod
    def _preserve_non_blank_source_quote(cls, value: str) -> str:
        # Reject empty/whitespace-only quotes, while preserving exact original wording/casing.
        if not value or not value.strip():
            raise ValueError("source_quote must be a non-empty verbatim quotation.")
        return value

    @field_validator("deadline_date")
    @classmethod
    def _validate_optional_iso_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            return date.fromisoformat(cleaned).isoformat()
        except ValueError as exc:
            raise ValueError(f"Invalid ISO deadline_date (expected YYYY-MM-DD): '{value}'") from exc

    @field_validator("applicability_scope", mode="before")
    @classmethod
    def _normalize_applicability_scope(cls, value: object) -> ApplicabilityStatus:
        if value is None:
            return ApplicabilityStatus.UNKNOWN
        if isinstance(value, ApplicabilityStatus):
            return value
        if isinstance(value, str):
            upper = value.strip().upper()
            if upper in {"EXPLICIT", "INFERRED", "UNKNOWN"}:
                return ApplicabilityStatus(upper)
            return ApplicabilityStatus(value.strip())
        raise ValueError(f"Invalid applicability_scope: {value}")


class NonActionableStatement(BaseModel):
    """Descriptive or contextual regulatory statement excluded from obligations."""

    model_config = ConfigDict(extra="forbid")

    statement_text: str = Field(min_length=1, max_length=3000)
    source_clause_id: str | None = Field(default=None, max_length=100)
    source_clause_number: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=500)


class ObligationExtractionResponse(BaseModel):
    """Top-level structured LLM output for clause-batch obligation extraction."""

    model_config = ConfigDict(extra="forbid")

    obligations: list[ExtractedObligation] = Field(default_factory=list)
    non_actionable_statements: list[NonActionableStatement | str] = Field(default_factory=list)
    processing_notes: list[str] = Field(default_factory=list)


_STAGE6_COVERAGE_OUTCOMES = {
    CoverageStatus.FULL_COVERAGE,
    CoverageStatus.PARTIAL_COVERAGE,
    CoverageStatus.NO_COVERAGE,
    CoverageStatus.UNCLEAR,
    CoverageStatus.NOT_APPLICABLE,
}


class SupportingEvidenceItem(BaseModel):
    """Policy/control evidence item cited by Gemini, subject to Python verification."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(min_length=1, max_length=100)
    chunk_id: str = Field(min_length=1, max_length=100)
    section_reference: str | None = Field(default=None, max_length=250)
    relevant_quotation: str = Field(min_length=1, max_length=5000)

    @field_validator("policy_id", "chunk_id")
    @classmethod
    def _strip_ids(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Identifier must not be empty.")
        return cleaned

    @field_validator("relevant_quotation")
    @classmethod
    def _preserve_quote(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("relevant_quotation must not be empty.")
        return value


class PolicyMappingResponse(BaseModel):
    """Structured Gemini output evaluating policy coverage of a regulatory obligation."""

    model_config = ConfigDict(extra="forbid")

    coverage_status: CoverageStatus
    coverage_explanation: str = Field(min_length=1, max_length=4000)
    covered_components: list[str] = Field(default_factory=list)
    uncovered_components: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    supporting_evidence: list[SupportingEvidenceItem] = Field(default_factory=list)
    mapping_notes: list[str] = Field(default_factory=list)

    @field_validator("coverage_status")
    @classmethod
    def _validate_stage6_outcome(cls, value: CoverageStatus) -> CoverageStatus:
        if value not in _STAGE6_COVERAGE_OUTCOMES:
            raise ValueError(
                f"coverage_status must be one of {[s.value for s in _STAGE6_COVERAGE_OUTCOMES]}"
            )
        return value

    @field_validator("coverage_explanation")
    @classmethod
    def _validate_explanation(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("coverage_explanation must not be empty.")
        return cleaned


class ComponentCoverageStatus(str, Enum):
    """Per-component coverage determination within a regulatory obligation."""

    COVERED = "COVERED"
    PARTIALLY_COVERED = "PARTIALLY_COVERED"
    NOT_COVERED = "NOT_COVERED"
    UNCLEAR = "UNCLEAR"
    NOT_APPLICABLE = "NOT_APPLICABLE"

    @classmethod
    def _missing_(cls, value: object) -> ComponentCoverageStatus | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == upper:
                return member
        return None


class RequirementComponent(BaseModel):
    """Granular material obligation component evaluated against internal evidence."""

    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1, max_length=60)
    requirement_text: str = Field(min_length=1, max_length=1500)
    component_type: str = Field(default="CORE_REQUIREMENT", min_length=1, max_length=100)
    coverage_status: ComponentCoverageStatus
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=30)
    gap_description: str | None = Field(default=None, max_length=2000)
    reasoning: str = Field(min_length=1, max_length=3000)
    uncertainty_reason: str | None = Field(default=None, max_length=1500)

    @field_validator("component_id", "requirement_text", "component_type", "reasoning")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace-only.")
        return cleaned

    @field_validator("supporting_evidence_ids")
    @classmethod
    def _clean_evidence_ids(cls, value: list[str]) -> list[str]:
        cleaned_ids: list[str] = []
        for item in value:
            s = item.strip()
            if s:
                cleaned_ids.append(s)
        return cleaned_ids


class GapAnalysisResponse(BaseModel):
    """Structured Gemini evidence-interpretation response for Stage 7 gap analysis.

    Forbids LLM-supplied `status`, `severity`, `severity_score`, or `review_priority`.
    """

    model_config = ConfigDict(extra="forbid")

    components: list[RequirementComponent] = Field(min_length=1, max_length=30)
    overall_explanation: str = Field(min_length=1, max_length=5000)
    missing_requirements: list[str] = Field(default_factory=list, max_length=50)
    partial_requirements: list[str] = Field(default_factory=list, max_length=50)
    contradictions: list[str] = Field(default_factory=list, max_length=50)
    uncertainties: list[str] = Field(default_factory=list, max_length=50)
    analysis_notes: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("overall_explanation")
    @classmethod
    def _validate_overall_explanation(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("overall_explanation must not be empty.")
        return cleaned

    @field_validator(
        "missing_requirements",
        "partial_requirements",
        "contradictions",
        "uncertainties",
        "analysis_notes",
    )
    @classmethod
    def _clean_string_lists(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


_ACTION_DRAFT_AMENDMENT_TYPES = {
    PolicyAmendmentType.NEW_POLICY_SECTION,
    PolicyAmendmentType.ADD_CLAUSE,
    PolicyAmendmentType.MODIFY_EXISTING_CLAUSE,
    PolicyAmendmentType.CLARIFY_EXISTING_REQUIREMENT,
}

_VALID_ACTION_PRIORITIES = {"URGENT", "HIGH", "NORMAL", "LOW", "CRITICAL", "MEDIUM"}


class CorrectiveActionSuggestion(BaseModel):
    """Structured corrective action recommendation returned by Gemini (never auto-approved)."""

    model_config = ConfigDict(extra="forbid")

    action_title: str = Field(min_length=1, max_length=300)
    action_description: str = Field(min_length=1, max_length=4000)
    reason: str = Field(min_length=1, max_length=2500)
    remediation_type: RemediationType
    department: str | None = Field(default=None, max_length=250)
    owner_role: str = Field(min_length=1, max_length=250)
    priority: str = Field(default="NORMAL", max_length=30)
    dependencies: list[str] = Field(default_factory=list, max_length=25)
    verification_criteria: str = Field(min_length=1, max_length=2500)
    source_obligation_ids: list[str] = Field(min_length=1, max_length=20)
    source_policy_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("action_title", "action_description", "reason", "owner_role", "verification_criteria")
    @classmethod
    def _validate_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace-only.")
        return cleaned

    @field_validator("priority")
    @classmethod
    def _validate_priority(cls, value: str) -> str:
        norm = value.strip().upper()
        if norm not in _VALID_ACTION_PRIORITIES:
            raise ValueError(
                f"priority must be one of {sorted(_VALID_ACTION_PRIORITIES)}, got '{value}'."
            )
        return norm

    @field_validator("dependencies", "source_obligation_ids", "source_policy_ids")
    @classmethod
    def _clean_id_lists(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


class ActionGenerationResponse(BaseModel):
    """Top-level structured Gemini output for corrective action generation."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(min_length=1, max_length=100)
    generation_status: ActionGenerationStatus = ActionGenerationStatus.DRAFT
    actions: list[CorrectiveActionSuggestion] = Field(default_factory=list, max_length=20)
    manual_review_reason: str | None = Field(default=None, max_length=2000)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    generation_summary: str = Field(min_length=1, max_length=3000)

    @field_validator("finding_id", "generation_summary")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace-only.")
        return cleaned

    @field_validator("assumptions")
    @classmethod
    def _clean_assumptions(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


class PolicyAmendmentDraft(BaseModel):
    """Structured policy/control amendment draft grounded in regulatory and internal text."""

    model_config = ConfigDict(extra="forbid")

    amendment_title: str = Field(min_length=1, max_length=300)
    amendment_type: PolicyAmendmentType
    target_policy_id: str | None = Field(default=None, max_length=100)
    target_section: str | None = Field(default=None, max_length=300)
    existing_wording: str | None = Field(default=None, max_length=5000)
    proposed_wording: str | None = Field(default=None, max_length=8000)
    amendment_rationale: str = Field(min_length=1, max_length=3000)
    regulatory_reference: str | None = Field(default=None, max_length=500)
    evidence_references: list[str] = Field(default_factory=list, max_length=30)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    review_notes: str | None = Field(default=None, max_length=2500)
    generation_status: AmendmentGenerationStatus = AmendmentGenerationStatus.DRAFT

    @field_validator("amendment_title", "amendment_rationale")
    @classmethod
    def _validate_title_and_rationale(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace-only.")
        return cleaned

    @field_validator("evidence_references", "assumptions")
    @classmethod
    def _clean_refs(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]

    @field_validator("proposed_wording")
    @classmethod
    def _strip_optional_wording(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    def model_post_init(self, __context: object) -> None:
        if (
            self.amendment_type in _ACTION_DRAFT_AMENDMENT_TYPES
            and self.generation_status == AmendmentGenerationStatus.DRAFT
            and not self.proposed_wording
        ):
            raise ValueError(
                "proposed_wording must be non-empty when generating a draft policy amendment."
            )


class PolicyAmendmentResponse(BaseModel):
    """Top-level structured Gemini output for policy amendment drafting."""

    model_config = ConfigDict(extra="forbid")

    amendments: list[PolicyAmendmentDraft] = Field(default_factory=list, max_length=15)
    generation_summary: str = Field(min_length=1, max_length=3000)

    @field_validator("generation_summary")
    @classmethod
    def _validate_summary(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("generation_summary must not be empty.")
        return cleaned
