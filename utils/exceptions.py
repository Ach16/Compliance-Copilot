"""Custom exception hierarchy for the Regulatory Compliance Copilot."""


class CopilotError(Exception):
    """Base exception for all application-specific errors."""


class ConfigurationError(CopilotError):
    """Raised when required application configuration is invalid."""


class ValidationError(CopilotError):
    """Raised when input data or file validation fails."""


class DuplicateEvidenceError(ValidationError):
    """Raised when an identical evidence file (matching SHA-256) already exists."""

    def __init__(self, message: str, *, existing_evidence: object | None = None) -> None:
        super().__init__(message)
        self.existing_evidence = existing_evidence


class DocumentProcessingError(CopilotError):
    """Raised when regulatory document ingestion or parsing fails."""


class LLMProviderError(CopilotError):
    """Raised when communication with the configured LLM provider fails."""


class LLMNotConfiguredError(LLMProviderError):
    """Raised when an LLM operation is requested without valid API credentials."""


class DatabaseError(CopilotError):
    """Raised when relational database initialization or persistence fails."""


class ReviewConflictError(DatabaseError):
    """Raised when an optimistic concurrency or state check fails during review."""


class VectorStoreError(CopilotError):
    """Raised when vector database operations fail."""
