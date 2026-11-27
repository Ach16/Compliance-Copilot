"""Safe JSON extraction and Pydantic validation for structured LLM responses."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError as PydanticValidationError

from ai.models import LLMUsageMetadata, StructuredLLMResponse
from utils.logger import get_logger

TModel = TypeVar("TModel", bound=BaseModel)

logger = get_logger("ai.response_parser")

_MARKDOWN_FENCE_RE = re.compile(
    r"```(?:json)?\s*\r?\n(?P<body>[\s\S]*?)\r?\n```",
    re.IGNORECASE,
)


def extract_json_text(raw_output: str) -> str:
    """Unwrap an optional Markdown JSON code fence or find outer JSON boundaries."""
    stripped = raw_output.strip()
    fence_match = _MARKDOWN_FENCE_RE.search(stripped)
    if fence_match:
        return fence_match.group("body").strip()

    start_brace = stripped.find("{")
    start_bracket = stripped.find("[")
    start = -1
    if start_brace != -1 and start_bracket != -1:
        start = min(start_brace, start_bracket)
    elif start_brace != -1:
        start = start_brace
    elif start_bracket != -1:
        start = start_bracket

    end_brace = stripped.rfind("}")
    end_bracket = stripped.rfind("]")
    end = max(end_brace, end_bracket)

    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]

    return stripped


def _format_pydantic_errors(exc: PydanticValidationError) -> list[str]:
    formatted: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<root>"
        msg = err.get("msg", "Validation error")
        formatted.append(f"{loc}: {msg}")
    return formatted


def parse_structured_response(
    raw_output: str | None,
    response_schema: type[TModel],
    *,
    provider: str = "",
    model: str = "",
    usage_metadata: LLMUsageMetadata | None = None,
    execution_time: float = 0.0,
    cached: bool = False,
) -> StructuredLLMResponse[TModel]:
    """Parse raw model text as JSON and validate against the given Pydantic model."""
    if raw_output is None or not raw_output.strip():
        msg = "Empty response received from LLM."
        logger.warning("Structured output validation failed (%s): %s", response_schema.__name__, msg)
        return StructuredLLMResponse[TModel](
            success=False,
            raw_response=raw_output,
            validation_errors=[msg],
            error=msg,
            error_type="validation_error",
            provider=provider,
            model=model,
            usage_metadata=usage_metadata,
            execution_time=execution_time,
            cached=cached,
        )

    json_candidate = extract_json_text(raw_output)
    parsed_json = None
    try:
        parsed_json = json.loads(json_candidate, strict=False)
    except json.JSONDecodeError:
        # Fallback 1: remove trailing commas before closing braces/brackets
        cleaned = re.sub(r",\s*([\]}])", r"\1", json_candidate)
        try:
            parsed_json = json.loads(cleaned, strict=False)
        except json.JSONDecodeError as exc:
            err_msg = f"Invalid JSON output: {exc.msg} (line {exc.lineno}, column {exc.colno})."
            logger.warning(
                "Structured output JSON parse failed for %s: %s. Raw snippet: %s",
                response_schema.__name__,
                err_msg,
                json_candidate[:400].replace("\n", " "),
            )
            return StructuredLLMResponse[TModel](
                success=False,
                raw_response=raw_output,
                validation_errors=[err_msg],
                error=err_msg,
                error_type="validation_error",
                provider=provider,
                model=model,
                usage_metadata=usage_metadata,
                execution_time=execution_time,
                cached=cached,
            )

    try:
        validated = response_schema.model_validate(parsed_json)
    except PydanticValidationError as exc:
        errors = _format_pydantic_errors(exc)
        err_msg = f"Schema validation failed for {response_schema.__name__}."
        logger.warning(
            "Structured output schema validation failed (%s): %d error(s).",
            response_schema.__name__,
            len(errors),
        )
        return StructuredLLMResponse[TModel](
            success=False,
            raw_response=raw_output,
            validation_errors=errors,
            error=err_msg,
            error_type="validation_error",
            provider=provider,
            model=model,
            usage_metadata=usage_metadata,
            execution_time=execution_time,
            cached=cached,
        )

    return StructuredLLMResponse[TModel](
        success=True,
        parsed_data=validated,
        raw_response=raw_output,
        validation_errors=[],
        provider=provider,
        model=model,
        usage_metadata=usage_metadata,
        execution_time=execution_time,
        cached=cached,
    )
