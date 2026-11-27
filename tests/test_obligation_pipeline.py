"""Stage 5 end-to-end integration tests with temporary SQLite DB and synthetic PDFs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest

from config.settings import PROJECT_ROOT, Settings, load_settings
from core.ingest import IngestionStatus, ingest_regulatory_pdf
from core.llm import GeminiLLMClient, LLMService
from core.obligation_extractor import extract_obligations
from database.db import database_connection, initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import Authority, CitationStatus, PipelineRunStatus

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _create_multipage_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text(
        (50, 72),
        "4.1 Board Governance\n"
        "Every NBFC shall establish a board-approved risk management framework\n",
    )
    p2 = doc.new_page()
    p2.insert_text(
        (50, 72),
        "and submit a compliance certificate by March 31, 2027.\n"
        "4.2 Incident Reporting\n"
        "All material cyber incidents must be reported within 6 hours of detection.",
    )
    doc.save(str(path))
    doc.close()
    return path


def _make_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaPipelineMockKey12345")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    return load_settings(env_file=_NONEXISTENT_ENV)


def test_full_pdf_to_verified_obligations_idempotency_and_partial_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ingest synthetic multi-page PDF, extract in batches, verify pages, handle partial failure & reruns."""
    db_path = tmp_path / "pipeline.db"
    circulars_dir = tmp_path / "circulars"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)

    pdf_path = _create_multipage_pdf(tmp_path / "nbfc_circular.pdf")
    ingest_res = ingest_regulatory_pdf(
        pdf_path,
        title="NBFC Risk & Cyber Circular",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert ingest_res.ingestion_status == IngestionStatus.SUCCESS
    assert ingest_res.document_id is not None

    doc_id = ingest_res.document_id
    clauses = clause_repo.get_clauses_by_document(doc_id, db_path=db_path)
    by_num = {c.clause_number: c for c in clauses}
    assert by_num["4.1"].page_number == 1
    assert by_num["4.1"].end_page == 2

    settings = _make_settings(monkeypatch)

    # Phase 1: Batch 1 succeeds, Batch 2 fails -> Partially Completed, Batch 1 preserved!
    call_idx = {"count": 0}

    class _PartialFailModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            call_idx["count"] += 1
            if call_idx["count"] == 1:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "obligations": [
                                {
                                    "requirement": "Submit compliance certificate by March 31, 2027.",
                                    "obligation_type": "Reporting",
                                    "regulatory_action": "Submit compliance certificate",
                                    "applicable_entity": "NBFC",
                                    "applicability_scope": "EXPLICIT",
                                    "deadline_text": "by March 31, 2027",
                                    "deadline_date": "2027-03-31",
                                    "deadline_type": "FIXED_DATE",
                                    "source_quote": "submit a compliance certificate by March 31, 2027.",
                                    "source_clause_id": by_num["4.1"].id,
                                    "source_clause_number": "4.1",
                                    "ambiguity_flag": False,
                                }
                            ]
                        }
                    ),
                    usage_metadata=None,
                )
            return SimpleNamespace(text="INVALID JSON ON BATCH 2", usage_metadata=None)

    service_partial = LLMService(
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_PartialFailModels()),
        ),
        settings=settings,
    )

    partial_summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=service_partial,
        batch_size=1,
    )
    assert partial_summary.status == PipelineRunStatus.PARTIALLY_COMPLETED
    assert partial_summary.total_batches == 2
    assert partial_summary.failed_batches == 1
    assert partial_summary.obligations_extracted == 1
    assert partial_summary.exact_citations == 1

    # Verify page number on multi-page clause 4.1 resolved specifically to page 2!
    persisted = obligation_repo.get_obligations_by_document(doc_id, db_path=db_path)
    assert len(persisted) == 1
    assert persisted[0].source_page_number == 2
    assert persisted[0].citation_status == CitationStatus.EXACT_MATCH

    # Phase 2: Retry full document extraction -> Batch 1 skipped idempotently, Batch 2 succeeds!
    class _FullSuccessModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            prompt_text = str(kwargs.get("contents", ""))
            if "4.1" in prompt_text:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "obligations": [
                                {
                                    "requirement": "Submit compliance certificate by March 31, 2027.",
                                    "obligation_type": "Reporting",
                                    "regulatory_action": "Submit compliance certificate",
                                    "applicable_entity": "NBFC",
                                    "applicability_scope": "EXPLICIT",
                                    "deadline_text": "by March 31, 2027",
                                    "deadline_date": "2027-03-31",
                                    "deadline_type": "FIXED_DATE",
                                    "source_quote": "submit a compliance certificate by March 31, 2027.",
                                    "source_clause_id": by_num["4.1"].id,
                                    "source_clause_number": "4.1",
                                    "ambiguity_flag": False,
                                }
                            ]
                        }
                    ),
                    usage_metadata=None,
                )
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "obligations": [
                            {
                                "requirement": "Report material cyber incidents within 6 hours of detection.",
                                "obligation_type": "Reporting",
                                "regulatory_action": "Report cyber incidents",
                                "deadline_text": "within 6 hours of detection",
                                "deadline_type": "RELATIVE",
                                "source_quote": "All material cyber incidents must be reported within 6 hours of detection.",
                                "source_clause_id": by_num["4.2"].id,
                                "source_clause_number": "4.2",
                                "ambiguity_flag": False,
                            }
                        ]
                    }
                ),
                usage_metadata=None,
            )

    service_full = LLMService(
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_FullSuccessModels()),
        ),
        settings=settings,
    )

    retry_summary = extract_obligations(
        doc_id,
        db_path=db_path,
        llm_service=service_full,
        batch_size=1,
    )
    assert retry_summary.status == PipelineRunStatus.COMPLETED
    assert retry_summary.obligations_skipped_idempotent == 1
    assert retry_summary.obligations_extracted == 1

    all_saved = obligation_repo.get_obligations_by_document(doc_id, db_path=db_path)
    assert len(all_saved) == 2

    latest_run = doc_repo.get_latest_pipeline_run(
        doc_id, "OBLIGATION_EXTRACTION", db_path=db_path
    )
    assert latest_run is not None
    assert latest_run.status == PipelineRunStatus.COMPLETED
    assert latest_run.clauses_processed == 2
    assert latest_run.exact_citations == 1

    with database_connection(db_path) as conn:
        cp_count = conn.execute(
            "SELECT COUNT(*) FROM clause_pages WHERE document_id = ?;",
            (doc_id,),
        ).fetchone()[0]
    assert cp_count >= 3
