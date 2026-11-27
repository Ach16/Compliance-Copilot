"""Stage 4 tests for deterministic LLM response caching."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from config.settings import PROJECT_ROOT, Settings, load_settings
from core.llm import GeminiLLMClient, LLMService

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


class _CacheItem(BaseModel):
    label: str


def _make_settings(monkeypatch: pytest.MonkeyPatch, *, model: str = "gemini-2.5-flash") -> Settings:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaCacheTestKey123456789")
    monkeypatch.setenv("GEMINI_MODEL", model)
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "true")
    return load_settings(env_file=_NONEXISTENT_ENV)


def test_identical_requests_hit_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Identical prompt + settings reuse the cached response without calling provider again."""
    calls = {"count": 0}

    class _CountingModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            calls["count"] += 1
            return SimpleNamespace(text="Cached output", usage_metadata=None)

    settings = _make_settings(monkeypatch)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_CountingModels()),
    )
    service = LLMService(client=client, settings=settings)

    first = service.generate("Evaluate clause 4.1")
    second = service.generate("Evaluate clause 4.1")

    assert first.success is True
    assert first.cached is False
    assert second.success is True
    assert second.cached is True
    assert second.content == first.content
    assert calls["count"] == 1


def test_different_prompt_or_model_creates_separate_cache_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Changing the prompt or model must miss the previous cache entry."""
    calls = {"count": 0}

    class _CountingModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            calls["count"] += 1
            return SimpleNamespace(text=f"Response #{calls['count']}", usage_metadata=None)

    settings_a = _make_settings(monkeypatch, model="gemini-2.5-flash")
    client_a = GeminiLLMClient(
        api_key=settings_a.gemini_api_key,
        model=settings_a.gemini_model,
        client=SimpleNamespace(models=_CountingModels()),
    )
    service = LLMService(client=client_a, settings=settings_a)

    r1 = service.generate("Prompt A")
    r2 = service.generate("Prompt B")
    assert r1.content == "Response #1"
    assert r2.content == "Response #2"
    assert calls["count"] == 2

    # Different model sharing the same cache object must miss
    settings_b = _make_settings(monkeypatch, model="gemini-2.5-pro")
    client_b = GeminiLLMClient(
        api_key=settings_b.gemini_api_key,
        model=settings_b.gemini_model,
        client=SimpleNamespace(models=_CountingModels()),
    )
    service_b = LLMService(client=client_b, settings=settings_b, cache=service.cache)
    r3 = service_b.generate("Prompt A")
    assert r3.cached is False
    assert r3.content == "Response #3"
    assert calls["count"] == 3


def test_failed_and_invalid_structured_requests_are_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed API calls and invalid JSON outputs must never be stored in cache."""
    calls = {"count": 0}

    class _RecoveringModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("Transient failure")
            if calls["count"] == 2:
                return SimpleNamespace(text="not-json", usage_metadata=None)
            return SimpleNamespace(text='{"label": "valid"}', usage_metadata=None)

    settings = _make_settings(monkeypatch)
    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_RecoveringModels()),
    )
    service = LLMService(client=client, settings=settings)

    # 1. Runtime error should not cache
    r_err = service.generate("Same prompt")
    assert r_err.success is False
    assert service.cache.size() == 0

    # 2. Invalid structured output should not cache
    s_bad = service.generate_structured("Structured prompt", _CacheItem)
    assert s_bad.success is False
    assert service.cache.size() == 0

    # 3. Subsequent valid structured call executes provider and caches success
    s_ok = service.generate_structured("Structured prompt", _CacheItem)
    assert s_ok.success is True
    assert s_ok.parsed_data == _CacheItem(label="valid")
    assert service.cache.size() == 1

    # 4. Repeat valid structured call hits cache
    s_cached = service.generate_structured("Structured prompt", _CacheItem)
    assert s_cached.cached is True
    assert calls["count"] == 3
