"""Tests for Stage 8 Pydantic validation, ID enforcement, ownership, and LLM error handling."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from ai.models import ActionGenerationResponse, CorrectiveActionSuggestion
from core.actions import (
    OWNER_ROLE_TO_BE_CONFIRMED,
    resolve_owner_recommendation,
    validate_action_suggestion,
)
from database.schemas import (
    ActionGenerationStatus,
    ApplicabilityStatus,
    CitationStatus,
    ObligationRecord,
    ObligationType,
    PolicyRecord,
    PolicySourceType,
    PolicyStatus,
    RemediationType,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import ValidationError


def test_corrective_action_model_validation_rules() -> None:
    valid = CorrectiveActionSuggestion(
        action_title="Update retention policy",
        action_description="Add 8-year KYC retention rule to Section 4.",
        reason="Closes 5-year vs 8-year retention gap.",
        remediation_type=RemediationType.POLICY_UPDATE,
        department="Compliance",
        owner_role="Chief Compliance Officer",
        priority="HIGH",
        verification_criteria="Approved policy v2 published in policy repository.",
        source_obligation_ids=["obl-1"],
        source_policy_ids=["pol-1"],
    )
    assert valid.remediation_type == RemediationType.POLICY_UPDATE

    # Empty description rejected
    with pytest.raises(PydanticValidationError):
        CorrectiveActionSuggestion(
            action_title="Blank",
            action_description="   ",
            reason="Reason",
            remediation_type=RemediationType.POLICY_UPDATE,
            owner_role="CISO",
            verification_criteria="Criteria",
            source_obligation_ids=["obl-1"],
        )

    # Invalid remediation type rejected
    with pytest.raises(PydanticValidationError):
        CorrectiveActionSuggestion(
            action_title="Bad type",
            action_description="Valid desc",
            reason="Reason",
            remediation_type="MadeUpType",  # type: ignore[arg-type]
            owner_role="CISO",
            verification_criteria="Criteria",
            source_obligation_ids=["obl-1"],
        )

    # Missing verification_criteria rejected
    with pytest.raises(PydanticValidationError):
        CorrectiveActionSuggestion(
            action_title="No verify",
            action_description="Valid desc",
            reason="Reason",
            remediation_type=RemediationType.TRAINING,
            owner_role="CISO",
            verification_criteria="  ",
            source_obligation_ids=["obl-1"],
        )

    # Gemini cannot inject extra fields like assigned_owner or approved_due_date
    with pytest.raises(PydanticValidationError):
        CorrectiveActionSuggestion(
            action_title="Bad extra",
            action_description="Valid desc",
            reason="Reason",
            remediation_type=RemediationType.POLICY_UPDATE,
            owner_role="CISO",
            verification_criteria="Artifact",
            source_obligation_ids=["obl-1"],
            assigned_owner="Alice Smith",  # type: ignore[call-arg]
        )


def test_id_validation_and_ownership_resolution() -> None:
    sug_bad_obl = CorrectiveActionSuggestion(
        action_title="Bad obl ref",
        action_description="Update control.",
        reason="Needed",
        remediation_type=RemediationType.CONTROL_IMPLEMENTATION,
        owner_role="CISO",
        verification_criteria="Signed log",
        source_obligation_ids=["unknown-obl-id"],
    )
    with pytest.raises(ValidationError, match="unknown obligation ID"):
        validate_action_suggestion(
            sug_bad_obl,
            allowed_obligation_ids={"real-obl-1"},
            allowed_policy_ids={"real-pol-1"},
        )

    sug_bad_pol = CorrectiveActionSuggestion(
        action_title="Bad pol ref",
        action_description="Update control.",
        reason="Needed",
        remediation_type=RemediationType.CONTROL_IMPLEMENTATION,
        owner_role="CISO",
        verification_criteria="Signed log",
        source_obligation_ids=["real-obl-1"],
        source_policy_ids=["hallucinated-pol"],
    )
    with pytest.raises(ValidationError, match="unknown policy ID"):
        validate_action_suggestion(
            sug_bad_pol,
            allowed_obligation_ids={"real-obl-1"},
            allowed_policy_ids={"real-pol-1"},
        )

    now = utc_now_iso()
    obl = ObligationRecord(
        id="00000000-0000-4000-8000-000000000001",
        clause_id="00000000-0000-4000-8000-000000000002",
        requirement="Keep logs.",
        obligation_type=ObligationType.MANDATORY,
        applicability_status=ApplicabilityStatus.EXPLICIT,
        responsible_function=None,
        source_quote="Keep logs.",
        citation_status=CitationStatus.EXACT_MATCH,
        ambiguity_flag=False,
        created_at=now,
        updated_at=now,
    )
    pol = PolicyRecord(
        id="00000000-0000-4000-8000-000000000003",
        source="Log Policy",
        source_type=PolicySourceType.POLICY,
        text="Logs retained.",
        department="IT Security",
        owner_role=None,
        status=PolicyStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )

    # Personal names rejected; unknown role falls back to OWNER_ROLE_TO_BE_CONFIRMED
    dept, role = resolve_owner_recommendation(
        suggested_department=None,
        suggested_role="Rahul Verma",
        obligation=obl,
        mapped_policies=[pol],
    )
    assert dept == "IT Security"
    assert role == OWNER_ROLE_TO_BE_CONFIRMED

    # Valid functional role accepted cleanly
    _, ok_role = resolve_owner_recommendation(
        suggested_department="Compliance",
        suggested_role="Information Security Manager",
        obligation=obl,
        mapped_policies=[pol],
    )
    assert ok_role == "Information Security Manager"


def test_action_generation_response_schema() -> None:
    resp = ActionGenerationResponse(
        finding_id="f-1",
        generation_status=ActionGenerationStatus.MANUAL_REVIEW_REQUIRED,
        actions=[],
        manual_review_reason="Citation unverified.",
        assumptions=["Waiting on PDF confirmation."],
        generation_summary="Deferred cleanly.",
    )
    assert resp.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED
