"""Stage 4 tests for GeminiLLMClient, LLMService, error handling, retries, and health status."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from config.settings import PROJECT_ROOT, Settings, load_settings
from core.llm import GeminiLLMClient, LLMService, get_llm_service
from utils.exceptions import LLMNotConfiguredError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


class _MockFindingDraft(BaseModel):
    summary: str
    confidence: float


def _make_settings(
    monkeypatch: pytest.MonkeyPatch,
    *,
    api_key: str | None = "AIzaFakeTestKey1234567890",
    llm_enabled: bool = True,
    max_retries: int = 2,
    cache_enabled: bool = True,
) -> Settings:
    if api_key is None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GEMINI_API_KEY", api_key)
    monkeypatch.setenv("LLM_ENABLED", "true" if llm_enabled else "false")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", str(max_retries))
    monkeypatch.setenv("LLM_CACHE_ENABLED", "true" if cache_enabled else "false")
    return load_settings(env_file=_NONEXISTENT_ENV)


def _fake_sdk_response(
    text: str,
    *,
    prompt_tokens: int = 15,
    output_tokens: int = 25,
    total_tokens: int = 40,
) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt_tokens,
            candidates_token_count=output_tokens,
            total_token_count=total_tokens,
        ),
    )


def _make_api_error(code: int, message: str) -> genai_errors.APIError:
    return genai_errors.APIError(
        code,
        {"error": {"code": code, "message": message}},
    )


def test_missing_api_key_returns_unavailable_response_without_crashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing API key returns structured failure and healthy false status without exceptions."""
    settings = _make_settings(monkeypatch, api_key=None)
    service = get_llm_service(settings)
    health = service.get_health_status()

    assert health.api_key_configured is False
    assert health.client_initialized is False
    assert health.available is False

    resp = service.generate("Analyze clause 4.1")
    assert resp.success is False
    assert resp.error_type == "not_configured"

    s_resp = service.generate_structured("Analyze clause 4.1", _MockFindingDraft)
    assert s_resp.success is False
    assert s_resp.error_type == "not_configured"


def test_disabled_llm_returns_disabled_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """When LLM_ENABLED=false, no SDK call is made and disabled response is returned."""
    settings = _make_settings(monkeypatch, llm_enabled=False)
    service = get_llm_service(settings)

    resp = service.generate("Hello")
    assert resp.success is False
    assert resp.error_type == "disabled"
    assert service.get_health_status().available is False


def test_successful_mocked_gemini_text_and_structured_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mocked Gemini SDK returns text and validated Pydantic structured responses."""
    init_calls: list[dict[str, Any]] = []
    generate_calls: list[dict[str, Any]] = []

    class _FakeModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            generate_calls.append(kwargs)
            config = kwargs.get("config")
            if getattr(config, "response_mime_type", None) == "application/json":
                return _fake_sdk_response('{"summary": "Requires annual review", "confidence": 0.92}')
            return _fake_sdk_response("Plain compliance summary")

    class _FakeGenAIClient:
        def __init__(self, **kwargs: Any) -> None:
            init_calls.append(kwargs)
            self.models = _FakeModels()

    monkeypatch.setattr("core.llm.genai.Client", _FakeGenAIClient)
    settings = _make_settings(monkeypatch)
    service = get_llm_service(settings)

    # Client initialized once on startup without issuing any API calls
    assert len(init_calls) == 1
    assert len(generate_calls) == 0

    health = service.get_health_status()
    assert health.available is True
    assert health.client_initialized is True
    assert len(generate_calls) == 0  # health check must not call API

    text_resp = service.generate("Summarize clause 4.1")
    assert text_resp.success is True
    assert text_resp.content == "Plain compliance summary"
    assert text_resp.usage_metadata is not None
    assert text_resp.usage_metadata.total_tokens == 40

    struct_resp = service.generate_structured("Extract finding", _MockFindingDraft)
    assert struct_resp.success is True
    assert struct_resp.parsed_data == _MockFindingDraft(
        summary="Requires annual review",
        confidence=0.92,
    )
    # Underlying client reused across both requests
    assert len(init_calls) == 1
    assert len(generate_calls) == 2


def test_rate_limit_and_server_error_retry_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient 429 and 503 APIErrors retry with backoff and succeed when recovered."""
    attempts = {"count": 0}
    sleep_delays: list[float] = []

    class _FlakyModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise _make_api_error(429, "Rate limit exceeded")
            if attempts["count"] == 2:
                raise _make_api_error(503, "Service temporarily unavailable")
            return _fake_sdk_response("Recovered response")

    fake_sdk_client = SimpleNamespace(models=_FlakyModels())
    settings = _make_settings(monkeypatch, max_retries=2)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=fake_sdk_client,
    )
    service = LLMService(client=client, settings=settings, sleep_fn=sleep_delays.append)

    resp = service.generate("Test transient recovery")
    assert resp.success is True
    assert resp.content == "Recovered response"
    assert attempts["count"] == 3
    assert sleep_delays == [0.5, 1.0]


def test_authentication_error_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-retryable 401 authentication errors fail on the first attempt."""
    attempts = {"count": 0}
    sleep_delays: list[float] = []

    class _AuthFailModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            attempts["count"] += 1
            raise _make_api_error(401, "API key not valid")

    settings = _make_settings(monkeypatch, max_retries=3)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_AuthFailModels()),
    )
    service = LLMService(client=client, settings=settings, sleep_fn=sleep_delays.append)

    resp = service.generate("Test auth failure")
    assert resp.success is False
    assert resp.error_type == "auth_error"
    assert attempts["count"] == 1
    assert sleep_delays == []


def test_timeout_exhausts_retry_limit_and_sets_last_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timeouts retry up to max_retries and stop cleanly with error metadata."""
    attempts = {"count": 0}
    sleep_delays: list[float] = []

    class _TimeoutModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            attempts["count"] += 1
            raise TimeoutError("Read timed out after 60s")

    settings = _make_settings(monkeypatch, max_retries=2)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_TimeoutModels()),
    )
    service = LLMService(client=client, settings=settings, sleep_fn=sleep_delays.append)

    resp = service.generate("Test timeout")
    assert resp.success is False
    assert resp.error_type == "timeout"
    assert attempts["count"] == 3  # initial attempt + 2 retries
    assert len(sleep_delays) == 2
    assert service.get_health_status().last_error is not None


def test_malformed_structured_response_fails_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed JSON from Gemini returns validation failure without retrying."""
    attempts = {"count": 0}

    class _BadJsonModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            attempts["count"] += 1
            return _fake_sdk_response("Not valid JSON at all")

    settings = _make_settings(monkeypatch, max_retries=3)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_BadJsonModels()),
    )
    service = LLMService(client=client, settings=settings)

    resp = service.generate_structured("Extract", _MockFindingDraft)
    assert resp.success is False
    assert resp.parsed_data is None
    assert resp.raw_response == "Not valid JSON at all"
    assert len(resp.validation_errors) >= 1
    assert attempts["count"] == 1


def test_low_level_client_still_raises_not_configured_when_key_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve Stage 1 contract on low-level LLMClient.generate_text."""
    settings = _make_settings(monkeypatch, api_key=None)
    client = GeminiLLMClient(api_key=settings.gemini_api_key, model=settings.gemini_model)
    with pytest.raises(LLMNotConfiguredError):
        client.generate_text("hello")
