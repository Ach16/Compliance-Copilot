"""Centralized configuration management for AI Regulatory Change & Compliance Copilot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from utils.exceptions import ConfigurationError

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE: Path = PROJECT_ROOT / ".env"

_VALID_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
_SUPPORTED_LLM_PROVIDERS = {"gemini"}
_PLACEHOLDER_SECRETS = {"your_gemini_api_key_here", "your_api_key_here", "REPLACE_ME"}


def _resolve_path(raw_path: str | None, default_relative: str) -> Path:
    """Resolve a configured path relative to the project root when not absolute."""
    candidate = Path(raw_path.strip()) if raw_path and raw_path.strip() else Path(default_relative)
    if candidate.is_absolute():
        return candidate
    return (PROJECT_ROOT / candidate).resolve()


def _normalize_optional_secret(raw_value: str | None) -> str | None:
    """Return a stripped secret string or None when empty or placeholder-only."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned or cleaned in _PLACEHOLDER_SECRETS:
        return None
    return cleaned


def _parse_bool(env_name: str, default_value: bool) -> bool:
    raw_val = os.getenv(env_name)
    if raw_val is None or not raw_val.strip():
        return default_value
    normalized = raw_val.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"Invalid boolean value for {env_name}: '{raw_val}'.")


def _parse_int_range(
    env_name: str,
    default_value: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    raw_val = os.getenv(env_name)
    if raw_val is None or not raw_val.strip():
        return default_value
    try:
        parsed = int(raw_val.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Invalid integer value for {env_name}: '{raw_val}'.") from exc
    if parsed < min_value or (max_value is not None and parsed > max_value):
        raise ConfigurationError(
            f"{env_name} must be >= {min_value}"
            + (f" and <= {max_value}" if max_value is not None else "")
            + f", got {parsed}."
        )
    return parsed


def _parse_float_range(
    env_name: str,
    default_value: float,
    *,
    min_value: float,
    max_value: float,
) -> float:
    raw_val = os.getenv(env_name)
    if raw_val is None or not raw_val.strip():
        return default_value
    try:
        parsed = float(raw_val.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Invalid float value for {env_name}: '{raw_val}'.") from exc
    if parsed < min_value or parsed > max_value:
        raise ConfigurationError(
            f"{env_name} must be between {min_value} and {max_value}, got {parsed}."
        )
    return parsed


def _parse_optional_positive_int(env_name: str, *, max_value: int = 3650) -> int | None:
    raw_val = os.getenv(env_name)
    if raw_val is None or not raw_val.strip():
        return None
    try:
        parsed = int(raw_val.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Invalid integer value for {env_name}: '{raw_val}'.") from exc
    if parsed < 1 or parsed > max_value:
        raise ConfigurationError(
            f"{env_name} must be between 1 and {max_value}, got {parsed}."
        )
    return parsed


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    project_root: Path
    gemini_api_key: str | None = field(repr=False)
    gemini_model: str
    gemini_temperature: float = 0.1
    gemini_max_output_tokens: int = 4096
    gemini_timeout_seconds: int = 60
    gemini_max_retries: int = 3
    gemini_api_key_fallback: str | None = field(default=None, repr=False)
    llm_provider: str = "gemini"
    llm_enabled: bool = True
    llm_cache_enabled: bool = True
    llm_cache_max_entries: int = 256
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    database_path: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "regulatory_compliance.db").resolve())
    chroma_persist_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "chroma_db").resolve())
    circulars_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "circulars").resolve())
    policies_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "policies").resolve())
    processed_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "processed").resolve())
    remediation_evidence_directory: Path = field(
        default_factory=lambda: (PROJECT_ROOT / "data" / "remediation_evidence").resolve()
    )
    answer_key_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "data" / "answer_key").resolve())
    logs_directory: Path = field(default_factory=lambda: (PROJECT_ROOT / "logs").resolve())
    log_level: str = "INFO"
    max_upload_size_mb: int = 20
    min_text_chars_per_page: int = 30
    obligation_extraction_version: str = "stage5_v1"
    obligation_batch_size: int = 5
    obligation_max_batch_chars: int = 12000
    obligation_max_clause_chars: int = 8000
    citation_probable_threshold: float = 90.0
    duplicate_similarity_threshold: float = 90.0
    policy_collection_name: str = "policy_evidence"
    policy_chunk_target_tokens: int = 500
    policy_chunk_overlap_tokens: int = 75
    policy_retrieval_top_k: int = 5
    policy_retrieval_min_similarity: float = 0.25
    policy_evidence_probable_threshold: float = 90.0
    policy_mapping_version: str = "stage6_v1"
    gap_analysis_version: str = "stage7_v1"
    severity_low_max: int = 19
    severity_medium_max: int = 39
    severity_high_max: int = 59
    priority_low_max: int = 1
    priority_normal_max: int = 3
    priority_high_max: int = 6
    action_generation_version: str = "stage8_v1"
    internal_remediation_sla_days: int | None = None
    review_demo_mode: bool = True
    demo_reviewer_id: str = "demo_compliance_officer"
    demo_reviewer_name: str = "Demo Compliance Officer"
    demo_reviewer_role: str = "COMPLIANCE_REVIEWER"
    max_evidence_size_mb: int = 15
    remediation_due_soon_days: int = 14

    @property
    def is_gemini_configured(self) -> bool:
        """Return True when a non-empty Gemini API key is configured."""
        return bool(self.gemini_api_key)

    @property
    def database_directory(self) -> Path:
        """Return the parent directory that holds the SQLite database file."""
        return self.database_path.parent

    def required_directories(self) -> dict[str, Path]:
        """Return mapping of logical directory names to resolved filesystem paths."""
        return {
            "database_directory": self.database_directory,
            "chroma_persist_directory": self.chroma_persist_directory,
            "circulars_directory": self.circulars_directory,
            "policies_directory": self.policies_directory,
            "processed_directory": self.processed_directory,
            "remediation_evidence_directory": self.remediation_evidence_directory,
            "answer_key_directory": self.answer_key_directory,
            "logs_directory": self.logs_directory,
        }

    def ensure_directories(self) -> dict[str, Path]:
        """Create required application directories if they do not already exist."""
        directories = self.required_directories()
        for path in directories.values():
            path.mkdir(parents=True, exist_ok=True)
        return directories

    def check_directories(self) -> dict[str, bool]:
        """Check existence of each required application directory."""
        return {name: path.is_dir() for name, path in self.required_directories().items()}

    def safe_summary(self) -> dict[str, Any]:
        """Return a non-sensitive configuration summary safe for logs and UI display."""
        return {
            "project_root": str(self.project_root),
            "llm_provider": self.llm_provider,
            "llm_enabled": self.llm_enabled,
            "gemini_configured": self.is_gemini_configured,
            "gemini_model": self.gemini_model,
            "gemini_temperature": self.gemini_temperature,
            "gemini_max_output_tokens": self.gemini_max_output_tokens,
            "gemini_timeout_seconds": self.gemini_timeout_seconds,
            "gemini_max_retries": self.gemini_max_retries,
            "llm_cache_enabled": self.llm_cache_enabled,
            "embedding_model": self.embedding_model,
            "database_path": str(self.database_path),
            "chroma_persist_directory": str(self.chroma_persist_directory),
            "circulars_directory": str(self.circulars_directory),
            "policies_directory": str(self.policies_directory),
            "processed_directory": str(self.processed_directory),
            "remediation_evidence_directory": str(self.remediation_evidence_directory),
            "answer_key_directory": str(self.answer_key_directory),
            "logs_directory": str(self.logs_directory),
            "log_level": self.log_level,
            "max_upload_size_mb": self.max_upload_size_mb,
            "max_evidence_size_mb": self.max_evidence_size_mb,
            "remediation_due_soon_days": self.remediation_due_soon_days,
            "min_text_chars_per_page": self.min_text_chars_per_page,
            "review_demo_mode": self.review_demo_mode,
            "demo_reviewer_id": self.demo_reviewer_id,
            "demo_reviewer_name": self.demo_reviewer_name,
            "demo_reviewer_role": self.demo_reviewer_role,
        }


_cached_settings: Settings | None = None


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from `.env` (if present) and process environment variables."""
    target_env = env_file or DEFAULT_ENV_FILE
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    raw_log_level = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()
    log_level = raw_log_level if raw_log_level in _VALID_LOG_LEVELS else "INFO"

    llm_provider = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()
    if llm_provider not in _SUPPORTED_LLM_PROVIDERS:
        raise ConfigurationError(
            f"Unsupported LLM_PROVIDER '{llm_provider}'. Supported providers: {sorted(_SUPPORTED_LLM_PROVIDERS)}."
        )

    gemini_model = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    if not gemini_model:
        raise ConfigurationError("GEMINI_MODEL must not be empty.")

    return Settings(
        project_root=PROJECT_ROOT,
        gemini_api_key=_normalize_optional_secret(os.getenv("GEMINI_API_KEY")),
        gemini_api_key_fallback=_normalize_optional_secret(os.getenv("GEMINI_API_KEY_FALLBACK")),
        gemini_model=gemini_model,
        gemini_temperature=_parse_float_range(
            "GEMINI_TEMPERATURE", 0.1, min_value=0.0, max_value=2.0
        ),
        gemini_max_output_tokens=_parse_int_range(
            "GEMINI_MAX_OUTPUT_TOKENS", 4096, min_value=1, max_value=65536
        ),
        gemini_timeout_seconds=_parse_int_range(
            "GEMINI_TIMEOUT_SECONDS", 60, min_value=1, max_value=600
        ),
        gemini_max_retries=_parse_int_range(
            "GEMINI_MAX_RETRIES", 3, min_value=0, max_value=10
        ),
        llm_provider=llm_provider,
        llm_enabled=_parse_bool("LLM_ENABLED", True),
        llm_cache_enabled=_parse_bool("LLM_CACHE_ENABLED", True),
        llm_cache_max_entries=_parse_int_range(
            "LLM_CACHE_MAX_ENTRIES", 256, min_value=1, max_value=10000
        ),
        embedding_model=(os.getenv("EMBEDDING_MODEL") or "BAAI/bge-small-en-v1.5").strip(),
        database_path=_resolve_path(os.getenv("DATABASE_PATH"), "data/regulatory_compliance.db"),
        chroma_persist_directory=_resolve_path(
            os.getenv("CHROMA_PERSIST_DIRECTORY"), "data/chroma_db"
        ),
        circulars_directory=_resolve_path(os.getenv("CIRCULARS_DIRECTORY"), "data/circulars"),
        policies_directory=_resolve_path(os.getenv("POLICIES_DIRECTORY"), "data/policies"),
        processed_directory=_resolve_path(os.getenv("PROCESSED_DIRECTORY"), "data/processed"),
        remediation_evidence_directory=_resolve_path(
            os.getenv("REMEDIATION_EVIDENCE_DIRECTORY"), "data/remediation_evidence"
        ),
        answer_key_directory=_resolve_path(os.getenv("ANSWER_KEY_DIRECTORY"), "data/answer_key"),
        logs_directory=_resolve_path(os.getenv("LOGS_DIRECTORY"), "logs"),
        log_level=log_level,
        max_upload_size_mb=_parse_int_range("MAX_UPLOAD_SIZE_MB", 20, min_value=1),
        min_text_chars_per_page=_parse_int_range("MIN_TEXT_CHARS_PER_PAGE", 30, min_value=1),
        obligation_extraction_version=(
            os.getenv("OBLIGATION_EXTRACTION_VERSION") or "stage5_v1"
        ).strip(),
        obligation_batch_size=_parse_int_range(
            "OBLIGATION_BATCH_SIZE", 5, min_value=1, max_value=50
        ),
        obligation_max_batch_chars=_parse_int_range(
            "OBLIGATION_MAX_BATCH_CHARS", 12000, min_value=500, max_value=100000
        ),
        obligation_max_clause_chars=_parse_int_range(
            "OBLIGATION_MAX_CLAUSE_CHARS", 8000, min_value=500, max_value=50000
        ),
        citation_probable_threshold=_parse_float_range(
            "CITATION_PROBABLE_THRESHOLD", 90.0, min_value=50.0, max_value=99.99
        ),
        duplicate_similarity_threshold=_parse_float_range(
            "DUPLICATE_SIMILARITY_THRESHOLD", 90.0, min_value=50.0, max_value=100.0
        ),
        policy_collection_name=(os.getenv("POLICY_COLLECTION_NAME") or "policy_evidence").strip(),
        policy_chunk_target_tokens=_parse_int_range(
            "POLICY_CHUNK_TARGET_TOKENS", 500, min_value=100, max_value=2000
        ),
        policy_chunk_overlap_tokens=_parse_int_range(
            "POLICY_CHUNK_OVERLAP_TOKENS", 75, min_value=0, max_value=500
        ),
        policy_retrieval_top_k=_parse_int_range(
            "POLICY_RETRIEVAL_TOP_K", 5, min_value=1, max_value=25
        ),
        policy_retrieval_min_similarity=_parse_float_range(
            "POLICY_RETRIEVAL_MIN_SIMILARITY", 0.25, min_value=0.0, max_value=1.0
        ),
        policy_evidence_probable_threshold=_parse_float_range(
            "POLICY_EVIDENCE_PROBABLE_THRESHOLD", 90.0, min_value=50.0, max_value=99.99
        ),
        policy_mapping_version=(os.getenv("POLICY_MAPPING_VERSION") or "stage6_v1").strip(),
        gap_analysis_version=(os.getenv("GAP_ANALYSIS_VERSION") or "stage7_v1").strip(),
        severity_low_max=_parse_int_range("SEVERITY_LOW_MAX", 19, min_value=0, max_value=99),
        severity_medium_max=_parse_int_range("SEVERITY_MEDIUM_MAX", 39, min_value=1, max_value=99),
        severity_high_max=_parse_int_range("SEVERITY_HIGH_MAX", 59, min_value=2, max_value=99),
        priority_low_max=_parse_int_range("PRIORITY_LOW_MAX", 1, min_value=0, max_value=20),
        priority_normal_max=_parse_int_range("PRIORITY_NORMAL_MAX", 3, min_value=1, max_value=20),
        priority_high_max=_parse_int_range("PRIORITY_HIGH_MAX", 6, min_value=2, max_value=30),
        action_generation_version=(os.getenv("ACTION_GENERATION_VERSION") or "stage8_v1").strip(),
        internal_remediation_sla_days=_parse_optional_positive_int("INTERNAL_REMEDIATION_SLA_DAYS"),
        review_demo_mode=_parse_bool("REVIEW_DEMO_MODE", True),
        demo_reviewer_id=(os.getenv("DEMO_REVIEWER_ID") or "demo_compliance_officer").strip(),
        demo_reviewer_name=(os.getenv("DEMO_REVIEWER_NAME") or "Demo Compliance Officer").strip(),
        demo_reviewer_role=(os.getenv("DEMO_REVIEWER_ROLE") or "COMPLIANCE_REVIEWER").strip().upper(),
        max_evidence_size_mb=_parse_int_range("MAX_EVIDENCE_SIZE_MB", 15, min_value=1, max_value=100),
        remediation_due_soon_days=_parse_int_range(
            "REMEDIATION_DUE_SOON_DAYS", 14, min_value=1, max_value=365
        ),
    )


def get_settings(reload: bool = False) -> Settings:
    """Return cached application settings, optionally reloading from environment."""
    global _cached_settings
    if _cached_settings is None or reload:
        _cached_settings = load_settings()
    return _cached_settings
