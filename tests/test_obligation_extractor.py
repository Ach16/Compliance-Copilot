"""Stage 5 unit tests for LLM-backed obligation_extractor edge cases and error handling."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from config.settings import PROJECT_ROOT, Settings, load_settings
from core.llm import GeminiLLMClient, LLMService
from core.obligation_extractor import extract_obligations
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    ObligationType,
    PipelineRunStatus,
    generate_uuid,
)
from utils.exceptions import LLMNotConfiguredError, ValidationError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _make_settings(monkeypatch: pytest.MonkeyPatch, *, api_key: str | None = "AIzaTestKey123456") -> Settings:
    if api_key is None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GEMINI_API_KEY", api_key)
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    return load_settings(env_file=_NONEXISTENT_ENV)


def _setup_doc_with_clauses(tmp_path: Path, texts: list[str]) -> tuple[Path, str, list[str]]:
    db_path = tmp_path / "extract_test.db"
    initialize_database(db_path=db_path)
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI InfoSec Master Direction",
            authority=Authority.RBI,
            reference_number="RBI/2026/01",
            file_name="rbi_infosec.pdf",
            file_path="data/circulars/rbi_infosec.pdf",
        ),
        db_path=db_path,
    )
    clause_ids: list[str] = []
    for idx, text in enumerate(texts, start=1):
        c = clause_repo.insert_clause(
            ClauseCreate(
                document_id=doc.id,
                clause_number=f"4.{idx}",
                page_number=idx,
                clause_text=text,
            ),
            db_path=db_path,
        )
        clause_ids.append(c.id)
    return db_path, doc.id, clause_ids


def _service_from_handler(settings: Settings, handler) -> LLMService:
    class _FakeModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(text=handler(kwargs), usage_metadata=None)

    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_FakeModels()),
    )
    return LLMService(client=client, settings=settings)


def test_successful_multi_obligation_and_non_actionable_exclusion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Single clause yields multiple verified obligations while non-actionable items are excluded."""
    clause_text = (
        "Every regulated entity shall establish a board-approved policy for information security "
        "and review such policy at least annually. Entities should also encourage staff training. "
        "This circular takes effect immediately."
    )
    db_path, doc_id, clause_ids = _setup_doc_with_clauses(tmp_path, [clause_text])
    settings = _make_settings(monkeypatch)

    def _handler(_kwargs: Any) -> str:
        return json.dumps(
            {
                "obligations": [
                    {
                        "requirement": "Establish a board-approved information security policy.",
                        "obligation_type": "Mandatory",
                        "regulatory_action": "Establish board-approved information security policy",
                        "applicable_entity": "Regulated Entities",
                        "applicability_scope": "EXPLICIT",
                        "deadline_text": None,
                        "deadline_type": "NOT_SPECIFIED",
                        "responsible_function": "Information Security",
                        "source_quote": "Every regulated entity shall establish a board-approved policy for information security",
                        "source_clause_id": clause_ids[0],
                        "source_clause_number": "4.1",
                        "ambiguity_flag": False,
                    },
                    {
                        "requirement": "Review the information security policy at least annually.",
                        "obligation_type": "Mandatory",
                        "regulatory_action": "Review policy annually",
                        "applicable_entity": "Regulated Entities",
                        "applicability_scope": "EXPLICIT",
                        "deadline_text": "at least annually",
                        "deadline_type": "RECURRING",
                        "source_quote": "review such policy at least annually.",
                        "source_clause_id": clause_ids[0],
                        "source_clause_number": "4.1",
                        "ambiguity_flag": False,
                    },
                    {
                        "requirement": "Effective date note",
                        "obligation_type": "Non-Actionable",
                        "regulatory_action": "None",
                        "source_quote": "This circular takes effect immediately.",
                        "source_clause_id": clause_ids[0],
                    },
                ],
                "non_actionable_statements": [
                    {
                        "statement_text": "This circular takes effect immediately.",
                        "source_clause_id": clause_ids[0],
                        "reason": "Commencement statement",
                    }
                ],
            }
        )

    summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=_service_from_handler(settings, _handler),
    )

    assert summary.status == PipelineRunStatus.COMPLETED
    assert summary.obligations_extracted == 2
    assert summary.exact_citations == 2
    saved = obligation_repo.get_obligations_by_document(doc_id, db_path=db_path)
    assert len(saved) == 2
    assert all(o.citation_status == CitationStatus.EXACT_MATCH for o in saved)
    assert all(o.obligation_type == ObligationType.MANDATORY for o in saved)


def test_empty_obligations_and_ambiguous_flagging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clauses with zero obligations succeed cleanly; ambiguous obligations preserve flags."""
    db_path, doc_id, clause_ids = _setup_doc_with_clauses(
        tmp_path,
        ["Definitions section explaining general terms.", "Entities shall take appropriate steps as needed."],
    )
    settings = _make_settings(monkeypatch)
    call_num = {"n": 0}

    def _handler(_kwargs: Any) -> str:
        call_num["n"] += 1
        if call_num["n"] == 1:
            return json.dumps({"obligations": [], "non_actionable_statements": ["Definitions"]})
        return json.dumps(
            {
                "obligations": [
                    {
                        "requirement": "Take appropriate steps as needed.",
                        "obligation_type": "Ambiguous",
                        "regulatory_action": "Take appropriate steps",
                        "source_quote": "Entities shall take appropriate steps as needed.",
                        "source_clause_id": clause_ids[1],
                        "ambiguity_flag": True,
                        "ambiguity_reason": "'Appropriate steps' is undefined.",
                    }
                ]
            }
        )

    summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=_service_from_handler(settings, _handler),
        batch_size=1,
    )
    assert summary.status == PipelineRunStatus.COMPLETED
    assert summary.obligations_extracted == 1
    assert summary.ambiguous_obligations == 1


def test_malformed_response_api_failure_and_missing_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Malformed JSON, API failures, missing docs, and missing API key fail cleanly."""
    db_path, doc_id, _ = _setup_doc_with_clauses(
        tmp_path, ["4.1 Banks shall maintain daily liquidity buffers."]
    )

    # Missing document
    settings = _make_settings(monkeypatch)
    with pytest.raises(ValidationError, match="Document not found"):
        extract_obligations(
            generate_uuid(),
            db_path=db_path,
            llm_service=_service_from_handler(settings, lambda _: "{}"),
        )

    # Missing Gemini API key -> LLMNotConfiguredError (never silent mock)
    unconfigured_settings = _make_settings(monkeypatch, api_key=None)
    with pytest.raises(LLMNotConfiguredError):
        extract_obligations(
            doc_id,
            db_path=db_path,
            llm_service=LLMService(
                client=GeminiLLMClient(api_key=None, model="gemini-2.5-flash"),
                settings=unconfigured_settings,
            ),
        )

    # Malformed model response -> Failed run
    bad_summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=_service_from_handler(settings, lambda _: "not-valid-json"),
    )
    assert bad_summary.status == PipelineRunStatus.FAILED
    assert bad_summary.failed_batches == 1

    # API exception -> Failed run
    def _raise_api(_kwargs: Any) -> str:
        raise RuntimeError("Simulated Gemini outage")

    err_summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=_service_from_handler(settings, _raise_api),
    )
    assert err_summary.status == PipelineRunStatus.FAILED
    assert "Simulated Gemini outage" in err_summary.batch_errors[0].error
