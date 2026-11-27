"""Reusable LLM timing, error classification, retry backoff, and response caching utilities."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

try:
    from google.genai import errors as genai_errors
    _GENAI_AVAILABLE = True
except ImportError:
    genai_errors = None  # type: ignore[assignment]
    _GENAI_AVAILABLE = False

from ai.models import LLMResponse, StructuredLLMResponse
from utils.exceptions import LLMNotConfiguredError
from utils.logger import get_logger

TResult = TypeVar("TResult")
TCacheValue = TypeVar("TCacheValue", LLMResponse, StructuredLLMResponse)

logger = get_logger("ai.llm_utils")

_API_KEY_REDACTION_RE = re.compile(r"(AIza[0-9A-Za-z\-_]{10,}|key=[0-9A-Za-z\-_]{10,})")


@dataclass(frozen=True)
class ClassifiedLLMError:
    """Normalized LLM failure metadata determining retry eligibility."""

    error_type: str
    message: str
    retryable: bool
    status_code: int | None = None


def sanitize_error_message(message: str) -> str:
    """Redact potential API keys or credential fragments from error strings."""
    return _API_KEY_REDACTION_RE.sub("[REDACTED]", message).strip()


def classify_llm_error(exc: Exception) -> ClassifiedLLMError:
    """Classify provider and transport exceptions into retryable vs permanent failures."""
    safe_msg = sanitize_error_message(str(exc)) or exc.__class__.__name__

    if isinstance(exc, LLMNotConfiguredError):
        return ClassifiedLLMError(
            error_type="not_configured",
            message=safe_msg,
            retryable=False,
        )

    if isinstance(exc, TimeoutError):
        return ClassifiedLLMError(
            error_type="timeout",
            message=f"LLM request timed out: {safe_msg}",
            retryable=True,
        )

    if isinstance(exc, (ConnectionError, OSError)):
        return ClassifiedLLMError(
            error_type="network_error",
            message=f"Transient network error during LLM call: {safe_msg}",
            retryable=True,
        )

    if genai_errors is not None and isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        lowered = safe_msg.lower()

        if code in {401, 403} or any(
            token in lowered for token in ("api key", "api_key", "unauthorized", "permission")
        ):
            return ClassifiedLLMError(
                error_type="auth_error",
                message=f"Authentication or permission error ({code}): {safe_msg}",
                retryable=False,
                status_code=code,
            )

        if code == 404 or "not found" in lowered or "unsupported" in lowered:
            return ClassifiedLLMError(
                error_type="unsupported_model",
                message=f"Unsupported or unknown model ({code}): {safe_msg}",
                retryable=False,
                status_code=code,
            )

        if code in {400, 422}:
            return ClassifiedLLMError(
                error_type="invalid_request",
                message=f"Invalid LLM request ({code}): {safe_msg}",
                retryable=False,
                status_code=code,
            )

        if code == 429 or any(
            token in lowered for token in ("rate limit", "resource exhausted", "quota")
        ):
            return ClassifiedLLMError(
                error_type="rate_limit",
                message=f"LLM rate limit or quota exceeded ({code}): {safe_msg}",
                retryable=True,
                status_code=code,
            )

        if code == 408 or "timeout" in lowered or "timed out" in lowered:
            return ClassifiedLLMError(
                error_type="timeout",
                message=f"LLM API request timed out ({code}): {safe_msg}",
                retryable=True,
                status_code=code,
            )

        if code is not None and 500 <= code < 600:
            return ClassifiedLLMError(
                error_type="server_error",
                message=f"Transient LLM server error ({code}): {safe_msg}",
                retryable=True,
                status_code=code,
            )

        return ClassifiedLLMError(
            error_type="api_error",
            message=f"LLM API error ({code}): {safe_msg}",
            retryable=False,
            status_code=code,
        )

    lowered = safe_msg.lower()
    if "timeout" in lowered or "timed out" in lowered:
        return ClassifiedLLMError(
            error_type="timeout",
            message=f"LLM request timed out: {safe_msg}",
            retryable=True,
        )

    return ClassifiedLLMError(
        error_type="unexpected_error",
        message=safe_msg,
        retryable=False,
    )


def execute_with_retry(
    operation: Callable[[], TResult],
    *,
    max_retries: int,
    base_delay: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[TResult | None, ClassifiedLLMError | None, float]:
    """Execute an LLM call with bounded exponential backoff on transient failures only."""
    start = time.perf_counter()
    last_error: ClassifiedLLMError | None = None

    for attempt in range(max_retries + 1):
        try:
            result = operation()
            duration = round(time.perf_counter() - start, 4)
            return result, None, duration
        except Exception as exc:
            classified = classify_llm_error(exc)
            last_error = classified

            if not classified.retryable or attempt >= max_retries:
                duration = round(time.perf_counter() - start, 4)
                logger.error(
                    "LLM execution failed (type=%s, retryable=%s, attempt=%d/%d): %s",
                    classified.error_type,
                    classified.retryable,
                    attempt + 1,
                    max_retries + 1,
                    classified.message,
                )
                return None, classified, duration

            delay = base_delay * (2**attempt)
            logger.warning(
                "Transient LLM failure (type=%s, attempt=%d/%d); retrying in %.2fs.",
                classified.error_type,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            sleep_fn(delay)

    duration = round(time.perf_counter() - start, 4)
    return None, last_error, duration


def build_cache_key(
    *,
    provider: str,
    model: str,
    temperature: float,
    max_output_tokens: int,
    system_prompt: str | None,
    user_prompt: str,
    response_schema_name: str | None = None,
) -> str:
    """Create a deterministic SHA-256 cache key from model, settings, and prompts."""
    payload = {
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "max_output_tokens": max_output_tokens,
        "system_prompt": system_prompt or "",
        "user_prompt": user_prompt,
        "response_schema_name": response_schema_name or "",
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class LLMCache:
    """Lightweight thread-safe bounded in-memory cache for successful LLM responses."""

    def __init__(self, *, enabled: bool = True, max_entries: int = 256) -> None:
        self._enabled = enabled
        self._max_entries = max(1, max_entries)
        self._store: OrderedDict[str, LLMResponse | StructuredLLMResponse] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def get(self, cache_key: str) -> LLMResponse | StructuredLLMResponse | None:
        """Retrieve a cached response copy marked with `cached=True`, or None on miss."""
        if not self._enabled:
            return None
        with self._lock:
            entry = self._store.get(cache_key)
            if entry is None:
                return None
            self._store.move_to_end(cache_key)
            return entry.model_copy(update={"cached": True})

    def set(self, cache_key: str, response: LLMResponse | StructuredLLMResponse) -> None:
        """Store a response only when `enabled=True` and `response.success=True`."""
        if not self._enabled or not response.success:
            return
        with self._lock:
            self._store[cache_key] = response.model_copy(update={"cached": False})
            self._store.move_to_end(cache_key)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        """Remove all cached entries."""
        with self._lock:
            self._store.clear()

    def size(self) -> int:
        """Return current number of cached entries."""
        with self._lock:
            return len(self._store)
