"""Stage 4 tests for structured JSON extraction and Pydantic response validation."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ai.models import LLMUsageMetadata
from ai.response_parser import parse_structured_response


class _SampleComplianceOutput(BaseModel):
    authority: str = Field(min_length=2)
    mandatory: bool
    clause_count: int = Field(ge=1)


def test_parse_valid_json() -> None:
    """Plain valid JSON passes Pydantic validation."""
    raw = '{"authority": "RBI", "mandatory": true, "clause_count": 3}'
    usage = LLMUsageMetadata(input_tokens=10, output_tokens=12, total_tokens=22)

    result = parse_structured_response(
        raw,
        _SampleComplianceOutput,
        provider="google-gemini",
        model="gemini-2.5-flash",
        usage_metadata=usage,
        execution_time=0.42,
    )

    assert result.success is True
    assert result.parsed_data is not None
    assert result.parsed_data.authority == "RBI"
    assert result.parsed_data.mandatory is True
    assert result.parsed_data.clause_count == 3
    assert result.validation_errors == []
    assert result.usage_metadata == usage


def test_parse_json_inside_markdown_fences() -> None:
    """Valid JSON enclosed in ```json ... ``` Markdown fences is unwrapped and validated."""
    raw = '```json\n{"authority": "SEBI", "mandatory": false, "clause_count": 2}\n```'
    result = parse_structured_response(raw, _SampleComplianceOutput)

    assert result.success is True
    assert result.parsed_data is not None
    assert result.parsed_data.authority == "SEBI"
    assert result.raw_response == raw


def test_parse_invalid_json_returns_structured_failure() -> None:
    """Malformed JSON fails without silent repair and preserves raw_response."""
    raw = '{"authority": "RBI", "mandatory": true,'
    result = parse_structured_response(raw, _SampleComplianceOutput)

    assert result.success is False
    assert result.parsed_data is None
    assert result.raw_response == raw
    assert len(result.validation_errors) == 1
    assert "Invalid JSON" in result.validation_errors[0]


def test_parse_missing_required_fields_fails_validation() -> None:
    """JSON missing required schema fields returns Pydantic validation errors."""
    raw = '{"authority": "IRDAI"}'
    result = parse_structured_response(raw, _SampleComplianceOutput)

    assert result.success is False
    assert result.parsed_data is None
    assert any("mandatory" in err for err in result.validation_errors)
    assert any("clause_count" in err for err in result.validation_errors)


def test_parse_pydantic_constraint_failure() -> None:
    """Constraint violations (e.g. clause_count < 1) return structured validation errors."""
    raw = '{"authority": "R", "mandatory": true, "clause_count": 0}'
    result = parse_structured_response(raw, _SampleComplianceOutput)

    assert result.success is False
    assert result.parsed_data is None
    assert len(result.validation_errors) >= 2


def test_parse_empty_or_none_response() -> None:
    """Empty strings and None produce structured failure responses."""
    for empty_val in (None, "", "   \n  "):
        result = parse_structured_response(empty_val, _SampleComplianceOutput)
        assert result.success is False
        assert result.parsed_data is None
        assert "Empty response" in result.validation_errors[0]
