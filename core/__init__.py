"""Core business logic layer exports and application initialization."""

from __future__ import annotations

from dataclasses import dataclass

from ai.models import LLMServiceHealth
from config.settings import Settings, get_settings
from core.llm import get_llm_client, get_llm_service
from utils.logger import get_logger, setup_logging


@dataclass(frozen=True)
class ApplicationStatus:
    """Non-sensitive runtime readiness summary for presentation and diagnostics."""

    app_name: str
    gemini_configured: bool
    llm_provider: str
    gemini_model: str
    embedding_model: str
    log_level: str
    database_path: str
    directory_status: dict[str, bool]

    @property
    def all_directories_ready(self) -> bool:
        """Return True when every required application directory exists."""
        return all(self.directory_status.values())


def initialize_application(reload_settings: bool = False) -> Settings:
    """Ensure required directories exist and initialize centralized logging."""
    settings = get_settings(reload=reload_settings)
    settings.ensure_directories()
    setup_logging(log_level=settings.log_level, log_file=settings.logs_directory / "app.log")
    logger = get_logger("core.init")
    logger.info(
        "Application initialized (gemini_configured=%s, model=%s).",
        settings.is_gemini_configured,
        settings.gemini_model,
    )
    return settings


def get_application_status(reload_settings: bool = False) -> ApplicationStatus:
    """Collect current directory and configuration status without exposing secrets."""
    settings = get_settings(reload=reload_settings)
    llm_client = get_llm_client(settings)
    return ApplicationStatus(
        app_name="AI Regulatory Change & Compliance Copilot",
        gemini_configured=llm_client.is_api_key_configured(),
        llm_provider=llm_client.provider_name,
        gemini_model=llm_client.model_name,
        embedding_model=settings.embedding_model,
        log_level=settings.log_level,
        database_path=str(settings.database_path),
        directory_status=settings.check_directories(),
    )


def get_llm_health_status(reload_settings: bool = False) -> LLMServiceHealth:
    """Return non-sensitive LLM provider availability without issuing a live API call."""
    service = get_llm_service(reload=reload_settings)
    return service.get_health_status()


__all__ = [
    "ApplicationStatus",
    "get_application_status",
    "get_llm_health_status",
    "initialize_application",
]
