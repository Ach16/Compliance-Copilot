"""Foundational architecture, configuration, and initialization tests."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from config.settings import PROJECT_ROOT, get_settings, load_settings
from core import get_application_status, initialize_application
from core.llm import get_llm_client
from utils.exceptions import LLMNotConfiguredError


def test_required_project_directories_exist() -> None:
    """Verify core project directories and data subdirectories exist."""
    expected_dirs = [
        PROJECT_ROOT / "api",
        PROJECT_ROOT / "frontend" / "src" / "app",
        PROJECT_ROOT / "core",
        PROJECT_ROOT / "database" / "repositories",
        PROJECT_ROOT / "ai" / "prompts",
        PROJECT_ROOT / "data" / "circulars",
        PROJECT_ROOT / "data" / "policies",
        PROJECT_ROOT / "data" / "processed",
        PROJECT_ROOT / "data" / "chroma_db",
        PROJECT_ROOT / "data" / "answer_key",
        PROJECT_ROOT / "config",
        PROJECT_ROOT / "utils",
        PROJECT_ROOT / "tests",
        PROJECT_ROOT / "logs",
    ]
    for directory in expected_dirs:
        assert directory.is_dir(), f"Expected directory missing: {directory}"


def test_configuration_loads_and_resolves_database_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify settings load cleanly and resolve paths relative to PROJECT_ROOT."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_PATH", "data/test_compliance.db")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = load_settings(env_file=PROJECT_ROOT / ".env.nonexistent")

    assert settings.project_root == PROJECT_ROOT
    assert settings.database_path == (PROJECT_ROOT / "data" / "test_compliance.db").resolve()
    assert settings.database_directory == settings.database_path.parent
    assert settings.log_level == "DEBUG"
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"


def test_environment_secrets_are_not_exposed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify API keys are masked in string representations and status summaries."""
    fake_secret = "AIzaSyExampleSecretValue12345"
    monkeypatch.setenv("GEMINI_API_KEY", fake_secret)

    settings = load_settings(env_file=PROJECT_ROOT / ".env.nonexistent")
    summary = settings.safe_summary()

    assert settings.is_gemini_configured is True
    assert summary["gemini_configured"] is True
    assert fake_secret not in repr(settings)
    assert fake_secret not in str(summary)


def test_missing_gemini_key_does_not_crash_initialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify app initialization succeeds even when GEMINI_API_KEY is absent."""
    monkeypatch.setattr("config.settings.DEFAULT_ENV_FILE", PROJECT_ROOT / ".env.nonexistent")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings(reload=True)

    settings = initialize_application(reload_settings=True)
    status = get_application_status(reload_settings=True)
    llm_client = get_llm_client(settings)

    assert settings.is_gemini_configured is False
    assert status.gemini_configured is False
    assert status.all_directories_ready is True
    assert llm_client.is_available() is False

    with pytest.raises(LLMNotConfiguredError):
        llm_client.generate_text("test prompt")


@pytest.mark.parametrize(
    "module_name",
    [
        "config",
        "config.settings",
        "utils",
        "utils.logger",
        "utils.file_utils",
        "utils.date_utils",
        "utils.exceptions",
        "database",
        "database.db",
        "database.schemas",
        "database.repositories.documents",
        "database.repositories.obligations",
        "database.repositories.policies",
        "database.repositories.findings",
        "database.repositories.reviews",
        "ai",
        "ai.embeddings",
        "core",
        "core.ingest",
        "core.extract",
        "core.verify",
        "core.map",
        "core.gap",
        "core.scoring",
        "core.actions",
        "core.llm",
        "api",
        "api.main",
    ],
)
def test_application_modules_import_cleanly(module_name: str) -> None:
    """Verify all foundational modules import without syntax or circular-import errors."""
    imported = importlib.import_module(module_name)
    assert imported is not None
