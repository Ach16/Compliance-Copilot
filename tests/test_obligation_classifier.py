"""Stage 5 unit tests for contextual regulatory obligation classification."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.llm import GeminiLLMClient, LLMService
from core.obligation_classifier import (
    classify_regulatory_statement,
    validate_obligation_classification,
)
from database.schemas import ObligationType
from utils.exceptions import LLMProviderError, ValidationError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def test_validate_obligation_classification_accepts_permitted_and_rejects_invalid() -> None:
    """Permitted 8 classifications normalize cleanly; unsupported labels fail."""
    assert validate_obligation_classification("Mandatory") == ObligationType.MANDATORY
    assert (
        validate_obligation_classification("Reporting / disclosure requirement")
        == ObligationType.REPORTING
    )
    assert (
        validate_obligation_classification("Conditional obligation")
        == ObligationType.CONDITIONAL
    )
    with pytest.raises(ValidationError):
        validate_obligation_classification("Suggested Best Guess")


def test_classify_regulatory_statement_uses_centralized_llm_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contextual classification goes through LLMService and preserves supporting_quote."""
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaMockClassifierKey12345")
    monkeypatch.setenv("LLM_ENABLED", "true")
    settings = load_settings(env_file=_NONEXISTENT_ENV)

    class _FakeModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(
                text=(
                    '{"obligation_type": "Prohibition", '
                    '"supporting_quote": "Regulated entities shall not outsource core compliance functions.", '
                    '"ambiguity_flag": false, '
                    '"ambiguity_reason": null, '
                    '"rationale": "Explicit prohibition using shall not."}'
                ),
                usage_metadata=None,
            )

    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_FakeModels()),
    )
    service = LLMService(client=client, settings=settings)

    res = classify_regulatory_statement(
        "Regulated entities shall not outsource core compliance functions.",
        clause_number="5.2",
        llm_service=service,
    )
    assert res.obligation_type == ObligationType.PROHIBITION
    assert "shall not outsource" in res.supporting_quote

    with pytest.raises(ValidationError):
        classify_regulatory_statement("   ", llm_service=service)


def test_classify_rejects_invalid_llm_classification_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid classification label returned by LLM fails validation cleanly."""
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaMockClassifierKey12345")
    settings = load_settings(env_file=_NONEXISTENT_ENV)

    class _BadModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(
                text=(
                    '{"obligation_type": "OptionalGuess", '
                    '"supporting_quote": "Some quote", '
                    '"ambiguity_flag": false, '
                    '"rationale": "Bad label"}'
                ),
                usage_metadata=None,
            )

    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_BadModels()),
    )
    service = LLMService(client=client, settings=settings)

    with pytest.raises(LLMProviderError):
        classify_regulatory_statement("Some regulatory text", llm_service=service)
