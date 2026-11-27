"""Stage 4 tests for LLM configuration loading, defaults, and validation."""

from __future__ import annotations

import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.llm import get_llm_client, get_llm_service
from utils.exceptions import ConfigurationError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def test_missing_api_key_and_default_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing or placeholder API keys leave LLM unconfigured with valid defaults."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    for var in (
        "GEMINI_MODEL",
        "GEMINI_TEMPERATURE",
        "GEMINI_MAX_OUTPUT_TOKENS",
        "GEMINI_TIMEOUT_SECONDS",
        "GEMINI_MAX_RETRIES",
        "LLM_PROVIDER",
        "LLM_ENABLED",
        "LLM_CACHE_ENABLED",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = load_settings(env_file=_NONEXISTENT_ENV)

    assert settings.is_gemini_configured is False
    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-2.5-flash"
    assert settings.gemini_temperature == pytest.approx(0.1)
    assert settings.gemini_max_output_tokens == 4096
    assert settings.gemini_timeout_seconds == 60
    assert settings.gemini_max_retries == 3
    assert settings.llm_provider == "gemini"
    assert settings.llm_enabled is True
    assert settings.llm_cache_enabled is True

    # Placeholder secret string should also normalize to None
    monkeypatch.setenv("GEMINI_API_KEY", "your_api_key_here")
    placeholder_settings = load_settings(env_file=_NONEXISTENT_ENV)
    assert placeholder_settings.is_gemini_configured is False


def test_valid_llm_configuration_and_secret_masking(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valid environment variables load properly without exposing the API key."""
    secret = "AIzaTestValidKey123456789"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("GEMINI_TEMPERATURE", "0.25")
    monkeypatch.setenv("GEMINI_MAX_OUTPUT_TOKENS", "2048")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "2")
    monkeypatch.setenv("LLM_PROVIDER", "GEMINI")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "false")

    settings = load_settings(env_file=_NONEXISTENT_ENV)
    summary = settings.safe_summary()

    assert settings.is_gemini_configured is True
    assert settings.gemini_model == "gemini-2.5-pro"
    assert settings.gemini_temperature == pytest.approx(0.25)
    assert settings.gemini_max_output_tokens == 2048
    assert settings.gemini_timeout_seconds == 45
    assert settings.gemini_max_retries == 2
    assert settings.llm_provider == "gemini"
    assert settings.llm_enabled is True
    assert settings.llm_cache_enabled is False
    assert secret not in repr(settings)
    assert secret not in str(summary)


def test_llm_disabled_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling LLM via LLM_ENABLED=false marks service unavailable even with a key."""
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestValidKey123456789")
    monkeypatch.setenv("LLM_ENABLED", "false")

    settings = load_settings(env_file=_NONEXISTENT_ENV)
    client = get_llm_client(settings)
    service = get_llm_service(settings)
    health = service.get_health_status()

    assert settings.llm_enabled is False
    assert client.is_api_key_configured() is True
    assert client.is_available() is False
    assert health.llm_enabled is False
    assert health.available is False


@pytest.mark.parametrize(
    ("env_key", "env_val"),
    [
        ("GEMINI_TEMPERATURE", "not_a_float"),
        ("GEMINI_TEMPERATURE", "2.5"),
        ("GEMINI_MAX_OUTPUT_TOKENS", "0"),
        ("GEMINI_TIMEOUT_SECONDS", "-5"),
        ("GEMINI_MAX_RETRIES", "-1"),
        ("LLM_ENABLED", "maybe"),
        ("LLM_PROVIDER", "unknown_provider"),
    ],
)
def test_invalid_llm_configuration_values_raise_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
    env_key: str,
    env_val: str,
) -> None:
    """Invalid numeric, boolean, or provider settings raise ConfigurationError."""
    monkeypatch.setenv(env_key, env_val)
    with pytest.raises(ConfigurationError):
        load_settings(env_file=_NONEXISTENT_ENV)
