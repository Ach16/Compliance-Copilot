"""Centralized provider-agnostic LLM abstraction, Gemini adapter, and LLM service."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, TypeVar

try:
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types
    _GENAI_AVAILABLE = True
except ImportError:
    genai = None  # type: ignore[assignment]
    genai_errors = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
    _GENAI_AVAILABLE = False
from pydantic import BaseModel

from ai.llm_utils import LLMCache, build_cache_key, execute_with_retry, sanitize_error_message
from ai.models import LLMResponse, LLMServiceHealth, LLMUsageMetadata, StructuredLLMResponse
from ai.prompt_manager import PromptManager
from ai.response_parser import parse_structured_response
from config.settings import Settings, get_settings
from utils.exceptions import ConfigurationError, LLMNotConfiguredError, LLMProviderError
from utils.logger import get_logger

TModel = TypeVar("TModel", bound=BaseModel)

logger = get_logger("core.llm")


class LLMClient(ABC):
    """Abstract provider interface isolating SDK-specific details from business logic."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider identifier."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured model identifier."""

    @abstractmethod
    def is_api_key_configured(self) -> bool:
        """Return True if non-empty credentials are present."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if provider is enabled and credentials allow API calls."""

    @abstractmethod
    def is_client_initialized(self) -> bool:
        """Return True if an underlying SDK client instance has been initialized."""

    @abstractmethod
    def generate_raw(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        response_mime_type: str | None = None,
        response_schema: type[BaseModel] | None = None,
    ) -> tuple[str, LLMUsageMetadata | None]:
        """Execute a raw provider generation call returning `(text, usage_metadata)`."""

    @abstractmethod
    def generate_text(self, prompt: str, *, system_instruction: str | None = None) -> str:
        """Generate a plain-text completion (raises on misconfiguration or provider failure)."""

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_instruction: str | None = None,
    ) -> TModel:
        """Generate a response validated against a Pydantic schema."""


def _clean_schema_for_gemini(schema: Any) -> Any:
    """Remove schema keywords not supported by the Google Gemini API."""
    if isinstance(schema, dict):
        return {
            k: _clean_schema_for_gemini(v)
            for k, v in schema.items()
            if k not in ("additionalProperties", "additional_properties", "title")
        }
    if isinstance(schema, list):
        return [_clean_schema_for_gemini(v) for v in schema]
    return schema


class GeminiLLMClient(LLMClient):
    """Google Gemini API provider implemented with the official `google-genai` SDK."""

    def __init__(
        self,
        api_key: str | None,
        model: str,
        *,
        fallback_api_key: str | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 4096,
        timeout_seconds: int = 60,
        enabled: bool = True,
        client: Any = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key and api_key.strip() else None
        fb_clean = fallback_api_key.strip() if fallback_api_key and fallback_api_key.strip() else None
        self._fallback_api_key = fb_clean if fb_clean and fb_clean != self._api_key else None
        self._model = model
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._timeout_seconds = timeout_seconds
        self._enabled = enabled
        self._client: Any = client
        self._fallback_client: Any = None

        if self._client is None and self.is_available():
            self._init_client()

    def _init_client(self) -> None:
        if self._client is not None:
            return
        if not self.is_available():
            return
        if not _GENAI_AVAILABLE or genai is None or types is None:
            return
        timeout_ms = max(1, int(self._timeout_seconds * 1000))
        self._client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        logger.info(
            "Initialized Gemini client (provider=%s, model=%s, timeout_s=%d).",
            self.provider_name,
            self._model,
            self._timeout_seconds,
        )

    @property
    def provider_name(self) -> str:
        return "google-gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def is_api_key_configured(self) -> bool:
        return bool(self._api_key)

    def is_available(self) -> bool:
        return _GENAI_AVAILABLE and self._enabled and self.is_api_key_configured()

    def is_client_initialized(self) -> bool:
        return self._client is not None

    def _ensure_client(self) -> Any:
        if not _GENAI_AVAILABLE:
            raise LLMNotConfiguredError(
                "google-genai package is not installed. Run: pip install google-genai"
            )
        if not self._enabled:
            raise LLMProviderError("LLM service is disabled (LLM_ENABLED=false).")
        if not self.is_api_key_configured():
            raise LLMNotConfiguredError(
                "GEMINI_API_KEY is not configured. Add it to your .env file to run LLM operations."
            )
        if self._client is None:
            self._init_client()
        return self._client

    @staticmethod
    def _extract_usage(response: Any) -> LLMUsageMetadata | None:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return None
        input_tokens = getattr(usage, "prompt_token_count", None)
        output_tokens = getattr(usage, "candidates_token_count", None)
        total_tokens = getattr(usage, "total_token_count", None)
        if input_tokens is None and output_tokens is None and total_tokens is None:
            return None
        return LLMUsageMetadata(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )

    def _build_config(
        self,
        *,
        system_instruction: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        response_mime_type: str | None,
        response_schema: type[BaseModel] | None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "temperature": self._temperature if temperature is None else temperature,
            "max_output_tokens": (
                self._max_output_tokens if max_output_tokens is None else max_output_tokens
            ),
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if response_mime_type:
            kwargs["response_mime_type"] = response_mime_type
        if response_schema is not None:
            if isinstance(response_schema, type) and issubclass(response_schema, BaseModel):
                kwargs["response_schema"] = _clean_schema_for_gemini(response_schema.model_json_schema())
                kwargs["response_mime_type"] = "application/json"
            else:
                kwargs["response_schema"] = response_schema
        if types is not None:
            return types.GenerateContentConfig(**kwargs)
        return kwargs

    def generate_raw(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        response_mime_type: str | None = None,
        response_schema: type[BaseModel] | None = None,
    ) -> tuple[str, LLMUsageMetadata | None]:
        client = self._ensure_client()
        config = self._build_config(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type=response_mime_type,
            response_schema=response_schema,
        )
        try:
            response = client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            if genai_errors is not None and isinstance(exc, genai_errors.APIError):
                code = getattr(exc, "code", None)
                err_str = str(exc).lower()
                # If a model is deprecated/unavailable (404) or timed out (504), attempt graceful fallback cascade.
                # Note: 429/503 are transient and handled by execute_with_retry backoff,
                # unless a distinct GEMINI_API_KEY_FALLBACK is configured for 429 rate-limit/quota failover.
                if (
                    self._fallback_api_key
                    and _GENAI_AVAILABLE
                    and genai is not None
                    and types is not None
                    and (
                        code == 429
                        or "resource_exhausted" in err_str
                        or "rate limit" in err_str
                        or "quota" in err_str
                    )
                ):
                    logger.warning(
                        "Primary Gemini API key hit rate limit/quota (%s); retrying with GEMINI_API_KEY_FALLBACK.",
                        code or "429",
                    )
                    if self._fallback_client is None:
                        timeout_ms = max(1, int(self._timeout_seconds * 1000))
                        self._fallback_client = genai.Client(
                            api_key=self._fallback_api_key,
                            http_options=types.HttpOptions(timeout=timeout_ms),
                        )
                    response = self._fallback_client.models.generate_content(
                        model=self._model,
                        contents=prompt,
                        config=config,
                    )
                elif (
                    code in (404, 504)
                    or "not available" in err_str
                    or "not found" in err_str
                    or "deadline" in err_str
                ):
                    fallback_models = [m for m in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.8-flash") if m != self._model]
                    fallback_success = False
                    for fb_model in fallback_models:
                        logger.warning(
                            "Model '%s' returned %s. Retrying with fallback model '%s'...",
                            self._model,
                            code or "error",
                            fb_model,
                        )
                        try:
                            response = client.models.generate_content(
                                model=fb_model,
                                contents=prompt,
                                config=config,
                            )
                            fallback_success = True
                            break
                        except Exception as fb_exc:
                            logger.warning("Fallback model '%s' failed: %s", fb_model, fb_exc)
                    if not fallback_success:
                        raise exc
                # If a model rejects `response_schema`, fall back to JSON mime type + Pydantic validation
                elif (
                    response_schema is not None
                    and getattr(exc, "code", None) == 400
                    and "schema" in err_str
                ):
                    logger.warning(
                        "Model '%s' rejected response_schema; falling back to JSON mime type.",
                        self._model,
                    )
                    fallback_config = self._build_config(
                        system_instruction=system_instruction,
                        temperature=temperature,
                        max_output_tokens=max_output_tokens,
                        response_mime_type=response_mime_type or "application/json",
                        response_schema=None,
                    )
                    response = client.models.generate_content(
                        model=self._model,
                        contents=prompt,
                        config=fallback_config,
                    )
                else:
                    raise
            else:
                raise

        text = getattr(response, "text", None)
        if text is None:
            text = ""
        usage = self._extract_usage(response)
        return str(text), usage

    def generate_text(self, prompt: str, *, system_instruction: str | None = None) -> str:
        if not self.is_api_key_configured():
            raise LLMNotConfiguredError(
                "GEMINI_API_KEY is not configured. Add it to your .env file to run LLM operations."
            )
        try:
            text, _ = self.generate_raw(prompt, system_instruction=system_instruction)
            return text
        except LLMProviderError:
            raise
        except Exception as exc:
            raise LLMProviderError(sanitize_error_message(str(exc))) from exc

    def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_instruction: str | None = None,
    ) -> TModel:
        if not self.is_api_key_configured():
            raise LLMNotConfiguredError(
                "GEMINI_API_KEY is not configured. Add it to your .env file to run LLM operations."
            )
        raw_text, _ = self.generate_raw(
            prompt,
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
        )
        parsed = parse_structured_response(
            raw_text,
            response_schema,
            provider=self.provider_name,
            model=self.model_name,
        )
        if not parsed.success or parsed.parsed_data is None:
            raise LLMProviderError("; ".join(parsed.validation_errors) or "Invalid structured output.")
        return parsed.parsed_data


class LLMService:
    """Centralized LLM execution service with retries, caching, prompt composition, and health status."""

    def __init__(
        self,
        *,
        client: LLMClient,
        settings: Settings,
        cache: LLMCache | None = None,
        prompt_manager: PromptManager | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._cache = cache or LLMCache(
            enabled=settings.llm_cache_enabled,
            max_entries=settings.llm_cache_max_entries,
        )
        self._prompt_manager = prompt_manager or PromptManager()
        self._sleep_fn = sleep_fn
        self._last_error: str | None = None

    @property
    def client(self) -> LLMClient:
        return self._client

    @property
    def cache(self) -> LLMCache:
        return self._cache

    def _resolve_system_prompt(
        self,
        system_prompt: str | None,
        use_system_base: bool,
    ) -> str | None:
        parts: list[str] = []
        if use_system_base:
            parts.append(self._prompt_manager.load_system_base())
        if system_prompt and system_prompt.strip():
            parts.append(system_prompt.strip())
        return "\n\n".join(parts) if parts else None

    def _precheck_failure(self) -> tuple[str, str] | None:
        if not self._settings.llm_enabled:
            return (
                "disabled",
                "LLM service is disabled via configuration (LLM_ENABLED=false).",
            )
        if not self._client.is_api_key_configured():
            return (
                "not_configured",
                "GEMINI_API_KEY is not configured. Add a valid key in .env to enable AI features.",
            )
        return None

    def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        use_system_base: bool = True,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        use_cache: bool = True,
    ) -> LLMResponse:
        """Execute an unstructured text generation request safely."""
        precheck = self._precheck_failure()
        if precheck is not None:
            err_type, err_msg = precheck
            self._last_error = err_msg
            return LLMResponse(
                success=False,
                provider=self._client.provider_name,
                model=self._client.model_name,
                error=err_msg,
                error_type=err_type,
            )

        if not prompt or not prompt.strip():
            msg = "Prompt must not be empty."
            return LLMResponse(
                success=False,
                provider=self._client.provider_name,
                model=self._client.model_name,
                error=msg,
                error_type="invalid_request",
            )

        resolved_system = self._resolve_system_prompt(system_prompt, use_system_base)
        eff_temp = self._settings.gemini_temperature if temperature is None else temperature
        eff_tokens = (
            self._settings.gemini_max_output_tokens
            if max_output_tokens is None
            else max_output_tokens
        )

        cache_key = build_cache_key(
            provider=self._client.provider_name,
            model=self._client.model_name,
            temperature=eff_temp,
            max_output_tokens=eff_tokens,
            system_prompt=resolved_system,
            user_prompt=prompt,
        )
        if use_cache:
            cached_resp = self._cache.get(cache_key)
            if isinstance(cached_resp, LLMResponse):
                logger.debug(
                    "LLM cache hit (provider=%s, model=%s).",
                    self._client.provider_name,
                    self._client.model_name,
                )
                return cached_resp

        logger.info(
            "Starting LLM request (provider=%s, model=%s).",
            self._client.provider_name,
            self._client.model_name,
        )

        retry_kwargs: dict[str, Any] = {"max_retries": self._settings.gemini_max_retries}
        if self._sleep_fn is not None:
            retry_kwargs["sleep_fn"] = self._sleep_fn

        raw_result, classified_err, duration = execute_with_retry(
            lambda: self._client.generate_raw(
                prompt,
                system_instruction=resolved_system,
                temperature=eff_temp,
                max_output_tokens=eff_tokens,
            ),
            **retry_kwargs,
        )

        if classified_err is not None or raw_result is None:
            err_type = classified_err.error_type if classified_err else "unexpected_error"
            err_msg = classified_err.message if classified_err else "LLM request failed."
            self._last_error = err_msg
            return LLMResponse(
                success=False,
                provider=self._client.provider_name,
                model=self._client.model_name,
                error=err_msg,
                error_type=err_type,
                execution_time=duration,
            )

        text, usage = raw_result
        self._last_error = None
        response = LLMResponse(
            success=True,
            content=text,
            provider=self._client.provider_name,
            model=self._client.model_name,
            usage_metadata=usage,
            execution_time=duration,
            cached=False,
        )
        if use_cache:
            self._cache.set(cache_key, response)
        logger.info(
            "Completed LLM request (provider=%s, model=%s, duration_s=%.3f).",
            self._client.provider_name,
            self._client.model_name,
            duration,
        )
        return response

    def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_prompt: str | None = None,
        use_system_base: bool = True,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        use_cache: bool = True,
    ) -> StructuredLLMResponse[TModel]:
        """Execute a structured JSON generation request and validate via Pydantic."""
        precheck = self._precheck_failure()
        if precheck is not None:
            err_type, err_msg = precheck
            self._last_error = err_msg
            return StructuredLLMResponse[TModel](
                success=False,
                validation_errors=[err_msg],
                error=err_msg,
                error_type=err_type,
                provider=self._client.provider_name,
                model=self._client.model_name,
            )

        if not prompt or not prompt.strip():
            msg = "Prompt must not be empty."
            return StructuredLLMResponse[TModel](
                success=False,
                validation_errors=[msg],
                error=msg,
                error_type="invalid_request",
                provider=self._client.provider_name,
                model=self._client.model_name,
            )

        resolved_system = self._resolve_system_prompt(system_prompt, use_system_base)
        eff_temp = self._settings.gemini_temperature if temperature is None else temperature
        eff_tokens = (
            self._settings.gemini_max_output_tokens
            if max_output_tokens is None
            else max_output_tokens
        )

        cache_key = build_cache_key(
            provider=self._client.provider_name,
            model=self._client.model_name,
            temperature=eff_temp,
            max_output_tokens=eff_tokens,
            system_prompt=resolved_system,
            user_prompt=prompt,
            response_schema_name=response_schema.__name__,
        )
        if use_cache:
            cached_resp = self._cache.get(cache_key)
            if isinstance(cached_resp, StructuredLLMResponse):
                logger.debug(
                    "Structured LLM cache hit (schema=%s, model=%s).",
                    response_schema.__name__,
                    self._client.model_name,
                )
                return cached_resp

        logger.info(
            "Starting structured LLM request (schema=%s, provider=%s, model=%s).",
            response_schema.__name__,
            self._client.provider_name,
            self._client.model_name,
        )

        retry_kwargs: dict[str, Any] = {"max_retries": self._settings.gemini_max_retries}
        if self._sleep_fn is not None:
            retry_kwargs["sleep_fn"] = self._sleep_fn

        raw_result, classified_err, duration = execute_with_retry(
            lambda: self._client.generate_raw(
                prompt,
                system_instruction=resolved_system,
                temperature=eff_temp,
                max_output_tokens=eff_tokens,
                response_mime_type="application/json",
                response_schema=response_schema,
            ),
            **retry_kwargs,
        )

        if classified_err is not None or raw_result is None:
            err_type = classified_err.error_type if classified_err else "unexpected_error"
            err_msg = classified_err.message if classified_err else "Structured LLM request failed."
            self._last_error = err_msg
            return StructuredLLMResponse[TModel](
                success=False,
                validation_errors=[err_msg],
                error=err_msg,
                error_type=err_type,
                provider=self._client.provider_name,
                model=self._client.model_name,
                execution_time=duration,
            )

        raw_text, usage = raw_result
        structured = parse_structured_response(
            raw_text,
            response_schema,
            provider=self._client.provider_name,
            model=self._client.model_name,
            usage_metadata=usage,
            execution_time=duration,
            cached=False,
        )
        if structured.success:
            self._last_error = None
            if use_cache:
                self._cache.set(cache_key, structured)
            logger.info(
                "Completed structured LLM request (schema=%s, duration_s=%.3f).",
                response_schema.__name__,
                duration,
            )
        else:
            self._last_error = structured.error
        return structured

    def get_health_status(self) -> LLMServiceHealth:
        """Return non-sensitive provider readiness without performing a live API call."""
        api_key_ok = self._client.is_api_key_configured()
        enabled = self._settings.llm_enabled
        initialized = self._client.is_client_initialized()
        available = _GENAI_AVAILABLE and enabled and api_key_ok and initialized

        if not _GENAI_AVAILABLE:
            status_msg = "google-genai package not installed. Run: pip install google-genai"
        elif not enabled:
            status_msg = "LLM service is disabled via LLM_ENABLED=false."
        elif not api_key_ok:
            status_msg = (
                "Gemini API key is not configured. Set GEMINI_API_KEY in .env to enable AI stages."
            )
        elif not initialized:
            status_msg = "API key configured, but provider client has not initialized."
        else:
            status_msg = "LLM service is configured and ready."

        return LLMServiceHealth(
            provider=self._client.provider_name,
            provider_configured=bool(self._settings.llm_provider),
            api_key_configured=api_key_ok,
            client_initialized=initialized,
            model=self._client.model_name,
            llm_enabled=enabled,
            available=available,
            status_message=status_msg,
            last_error=self._last_error,
        )

    def check_connectivity(self) -> LLMResponse:
        """Explicit user-triggered connectivity check against the configured provider."""
        return self.generate(
            "Respond with OK.",
            use_system_base=False,
            max_output_tokens=16,
            use_cache=False,
        )


def get_llm_client(settings: Settings | None = None) -> LLMClient:
    """Instantiate the configured LLM provider adapter without requiring live credentials."""
    resolved = settings or get_settings()
    if resolved.llm_provider != "gemini":
        raise ConfigurationError(f"Unsupported LLM provider: {resolved.llm_provider}")

    logger.debug(
        "Creating Gemini client adapter (model=%s, configured=%s, enabled=%s).",
        resolved.gemini_model,
        resolved.is_gemini_configured,
        resolved.llm_enabled,
    )
    return GeminiLLMClient(
        api_key=resolved.gemini_api_key,
        fallback_api_key=resolved.gemini_api_key_fallback,
        model=resolved.gemini_model,
        temperature=resolved.gemini_temperature,
        max_output_tokens=resolved.gemini_max_output_tokens,
        timeout_seconds=resolved.gemini_timeout_seconds,
        enabled=resolved.llm_enabled,
    )


_default_service: LLMService | None = None


def get_llm_service(
    settings: Settings | None = None,
    *,
    reload: bool = False,
) -> LLMService:
    """Return the centralized LLMService instance, rebuilding when settings change."""
    global _default_service
    if settings is not None:
        return LLMService(client=get_llm_client(settings), settings=settings)

    resolved = get_settings(reload=reload)
    if _default_service is None or reload or _default_service._settings != resolved:
        _default_service = LLMService(client=get_llm_client(resolved), settings=resolved)
    return _default_service
