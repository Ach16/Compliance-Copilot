"""Prompt template loader and controlled placeholder substitution manager."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from utils.exceptions import ConfigurationError, ValidationError

DEFAULT_PROMPTS_DIR: Path = Path(__file__).resolve().parent / "prompts"
_PLACEHOLDER_PATTERN = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
_VALID_TEMPLATE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


class PromptManager:
    """Loads prompt templates from `ai/prompts/` and performs safe placeholder substitution."""

    def __init__(self, prompts_dir: Path | None = None) -> None:
        self._prompts_dir = (prompts_dir or DEFAULT_PROMPTS_DIR).resolve()

    @property
    def prompts_dir(self) -> Path:
        """Return the resolved directory containing prompt templates."""
        return self._prompts_dir

    def _resolve_template_path(self, template_name: str) -> Path:
        cleaned = template_name.strip()
        if not cleaned or not _VALID_TEMPLATE_NAME.match(cleaned):
            raise ValidationError(f"Invalid prompt template name: '{template_name}'.")
        filename = cleaned if cleaned.endswith(".txt") else f"{cleaned}.txt"
        candidate = (self._prompts_dir / filename).resolve()
        if not candidate.is_relative_to(self._prompts_dir):
            raise ValidationError(f"Unsafe prompt template path rejected: '{template_name}'.")
        if not candidate.is_file():
            raise ConfigurationError(f"Prompt template file not found: {candidate.name}")
        return candidate

    def load_template(self, template_name: str) -> str:
        """Load and validate a prompt template file from disk."""
        template_path = self._resolve_template_path(template_name)
        content = template_path.read_text(encoding="utf-8").strip()
        if not content:
            raise ConfigurationError(f"Prompt template '{template_path.name}' is empty.")
        return content

    def get_placeholders(self, template_text: str) -> set[str]:
        """Return the set of declared `{{placeholder}}` names in a template string."""
        return set(_PLACEHOLDER_PATTERN.findall(template_text))

    def render_prompt(
        self,
        template_name: str,
        variables: Mapping[str, Any] | None = None,
    ) -> str:
        """Load a template and substitute declared `{{placeholder}}` keys in a single pass."""
        template_text = self.load_template(template_name)
        required_keys = self.get_placeholders(template_text)
        supplied = dict(variables or {})

        missing_keys = sorted(key for key in required_keys if key not in supplied)
        if missing_keys:
            raise ValidationError(
                f"Missing required placeholder(s) for template '{template_name}': "
                f"{', '.join(missing_keys)}"
            )

        def _replace(match: re.Match[str]) -> str:
            key = match.group(1)
            value = supplied[key]
            return "" if value is None else str(value)

        return _PLACEHOLDER_PATTERN.sub(_replace, template_text)

    def load_system_base(self) -> str:
        """Load the foundational system instruction template (`system_base.txt`)."""
        return self.load_template("system_base.txt")

    def compose_prompts(
        self,
        task_prompt_name: str,
        variables: Mapping[str, Any] | None = None,
        *,
        include_system_base: bool = True,
    ) -> tuple[str | None, str]:
        """Return `(system_prompt, rendered_task_prompt)` without mutating unrelated placeholders."""
        rendered_task = self.render_prompt(task_prompt_name, variables=variables)
        system_prompt = self.load_system_base() if include_system_base else None
        return system_prompt, rendered_task
