"""Stage 4 tests for prompt template loading and controlled placeholder substitution."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai.prompt_manager import PromptManager
from utils.exceptions import ConfigurationError, ValidationError


def test_load_valid_system_base_and_future_templates() -> None:
    """Built-in system_base and staged placeholder templates load cleanly."""
    manager = PromptManager()
    system_base = manager.load_system_base()

    assert "regulatory compliance analysis assistant" in system_base.lower()
    assert "do not treat" in system_base.lower() or "never present" in system_base.lower()

    for name in (
        "obligation_extraction.txt",
        "policy_mapping.txt",
        "gap_analysis.txt",
        "action_generation.txt",
    ):
        assert len(manager.load_template(name)) > 0


def test_missing_prompt_file_raises_configuration_error(tmp_path: Path) -> None:
    """Missing template files raise a clear ConfigurationError."""
    manager = PromptManager(prompts_dir=tmp_path)
    with pytest.raises(ConfigurationError, match="not found"):
        manager.load_template("nonexistent_prompt.txt")


def test_missing_placeholder_raises_validation_error(tmp_path: Path) -> None:
    """Rendering a template without all declared placeholders raises ValidationError."""
    (tmp_path / "task.txt").write_text(
        "Clause {{clause_number}}: {{clause_text}}",
        encoding="utf-8",
    )
    manager = PromptManager(prompts_dir=tmp_path)

    with pytest.raises(ValidationError, match="clause_text"):
        manager.render_prompt("task.txt", {"clause_number": "4.1"})


def test_placeholder_substitution_preserves_json_braces_and_prevents_double_expansion(
    tmp_path: Path,
) -> None:
    """JSON braces are untouched and placeholder-like text inside user values is not re-expanded."""
    (tmp_path / "structured_task.txt").write_text(
        'Return JSON like {"clause": "<num>"} for {{clause_number}}:\n{{clause_text}}',
        encoding="utf-8",
    )
    manager = PromptManager(prompts_dir=tmp_path)

    rendered = manager.render_prompt(
        "structured_task.txt",
        {
            "clause_number": "4.1",
            "clause_text": "Text containing literal {{unrelated_token}} marker.",
            "extra_unused": "ignored",
        },
    )

    assert '{"clause": "<num>"}' in rendered
    assert "for 4.1:" in rendered
    assert "literal {{unrelated_token}} marker." in rendered


def test_compose_prompts_combines_system_base_and_task(tmp_path: Path) -> None:
    """compose_prompts returns system_base.txt alongside the rendered task prompt."""
    (tmp_path / "system_base.txt").write_text("Base compliance instruction.", encoding="utf-8")
    (tmp_path / "extract.txt").write_text("Analyze: {{text}}", encoding="utf-8")
    manager = PromptManager(prompts_dir=tmp_path)

    system_prompt, user_prompt = manager.compose_prompts("extract.txt", {"text": "Clause 1"})
    assert system_prompt == "Base compliance instruction."
    assert user_prompt == "Analyze: Clause 1"

    no_sys, user_only = manager.compose_prompts(
        "extract.txt",
        {"text": "Clause 2"},
        include_system_base=False,
    )
    assert no_sys is None
    assert user_only == "Analyze: Clause 2"
