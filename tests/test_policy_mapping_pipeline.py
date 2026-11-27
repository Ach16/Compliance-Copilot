"""End-to-end integration tests for the Stage 6 Policy Mapping Pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest

from ai.embeddings import EmbeddingProvider
from config.settings import PROJECT_ROOT, load_settings
from core.ingest import IngestionStatus, ingest_regulatory_pdf
from core.llm import GeminiLLMClient, LLMService
from core.policy_ingest import (
    PolicyIngestionStatus,
    get_chunks_for_policy,
    ingest_control_entry,
    ingest_policy_document,
)
from core.policy_mapping_pipeline import (
    get_policy_index_consistency,
    reindex_active_policies,
    run_policy_mapping,
)
from core.policy_vector_store import PolicyVectorStore
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    Authority,
    CitationStatus,
    CoverageStatus,
    EvidenceVerificationStatus,
    ObligationCreate,
    ObligationType,
    PipelineRunStatus,
)

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _embedder() -> EmbeddingProvider:
    class _Model:
        def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
            out: list[list[float]] = []
            for text in texts:
                low = text.lower()
                out.append(
                    [
                        1.0 if ("policy" in low or "board" in low or "security" in low) else 0.1,
                        1.0 if ("incident" in low or "cert-in" in low or "6 hours" in low) else 0.1,
                        0.2,
                    ]
                )
            return out

    return EmbeddingProvider(model_name="fake-bge", model_loader=lambda _: _Model())


def _create_reg_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (50, 72),
        "1.1 Governance Policy\n"
        "Every regulated entity shall maintain a Board-approved Information Security Policy.\n"
        "1.2 Cyber Incident Reporting\n"
        "Entities shall report material cyber incidents within 6 hours.\n",
    )
    doc.save(str(path))
    doc.close()
    return path


def _seed_reg_obligations(db_path: Path, circulars_dir: Path) -> tuple[str, str, str]:
    pdf = _create_reg_pdf(circulars_dir.parent / "reg_circular.pdf")
    ing = ingest_regulatory_pdf(
        pdf,
        title="RBI Cyber Framework",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert ing.ingestion_status == IngestionStatus.SUCCESS
    assert ing.document_id
    clauses = clause_repo.get_clauses_by_document(ing.document_id, db_path=db_path)
    by_num = {c.clause_number: c for c in clauses}

    o1, o2 = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=by_num["1.1"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Maintain a Board-approved Information Security Policy.",
                    source_quote="Every regulated entity shall maintain a Board-approved Information Security Policy.",
                    source_page_number=1,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
            (
                ObligationCreate(
                    clause_id=by_num["1.2"].id,
                    obligation_type=ObligationType.REPORTING,
                    requirement="Report material cyber incidents within 6 hours.",
                    source_quote="Entities shall report material cyber incidents within 6 hours.",
                    source_page_number=1,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
        ],
        db_path=db_path,
    )
    return ing.document_id, o1.id, o2.id


def test_end_to_end_mapping_partial_failure_idempotency_and_reprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "pipe.db"
    circulars_dir = tmp_path / "circulars"
    policies_dir = tmp_path / "policies"
    chroma_dir = tmp_path / "chroma"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)

    doc_id, _o1_id, o2_id = _seed_reg_obligations(db_path, circulars_dir)
    p1 = ingest_policy_document(
        b"1. Information Security Governance\n"
        b"The Board reviews and approves the Enterprise Information Security Policy annually.",
        file_name="infosec.txt",
        title="Enterprise InfoSec Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    c_ctrl = ingest_control_entry(
        control_id="CTRL-IR-06",
        title="Incident Reporting Control",
        description="Security Operations logs incidents and escalates to CERT-In within 24 hours.",
        db_path=db_path,
    )
    assert p1.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert c_ctrl.ingestion_status == PolicyIngestionStatus.SUCCESS
    assert p1.policy_id and c_ctrl.policy_id

    emb = _embedder()
    store = PolicyVectorStore(persist_directory=chroma_dir, use_native_probe=True)
    reindex_summary = reindex_active_policies(
        db_path=db_path, vector_store=store, embedding_provider=emb
    )
    assert reindex_summary["active_policies"] == 2
    assert store.check_consistency(db_path=db_path).is_consistent

    p1_chunk = get_chunks_for_policy(p1.policy_id, db_path=db_path)[0]
    ctrl_chunk = get_chunks_for_policy(c_ctrl.policy_id, db_path=db_path)[0]

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaStage6MockKey999")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "false")
    settings = load_settings(env_file=_NONEXISTENT_ENV)

    # Phase 1: 1st obligation succeeds, 2nd fails -> PARTIALLY_COMPLETED, 1st mapping preserved
    phase1_calls = {"n": 0}

    class _Phase1Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            phase1_calls["n"] += 1
            if "Board-approved Information Security Policy" in str(kwargs.get("contents", "")):
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "coverage_status": "FULL_COVERAGE",
                            "coverage_explanation": "Board approval is explicitly established in InfoSec Policy.",
                            "covered_components": ["Board-approved Information Security Policy"],
                            "uncovered_components": [],
                            "supporting_evidence": [
                                {
                                    "policy_id": p1.policy_id,
                                    "chunk_id": p1_chunk.id,
                                    "section_reference": "1.",
                                    "relevant_quotation": "The Board reviews and approves the Enterprise Information Security Policy annually.",
                                }
                            ],
                            "uncertainties": [],
                            "conflicting_evidence": [],
                            "mapping_notes": [],
                        }
                    ),
                    usage_metadata=None,
                )
            raise RuntimeError("Transient rate limit on second obligation")

    svc1 = LLMService(
        settings=settings,
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_Phase1Models()),
        ),
        cache=None,
    )
    run1 = run_policy_mapping(
        document_id=doc_id,
        db_path=db_path,
        vector_store=store,
        embedding_provider=emb,
        llm_service=svc1,
    )
    assert run1.status == PipelineRunStatus.PARTIALLY_COMPLETED
    assert run1.obligations_processed == 1
    assert len(run1.failed_obligations) == 1
    assert run1.total_mappings_created == 1

    # Phase 2: Re-run without force -> skips 1st obligation, completes 2nd (with unverified quote -> requires_review=True)
    class _Phase2Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "coverage_status": "PARTIAL_COVERAGE",
                        "coverage_explanation": "Internal timeline is 24h vs required 6h.",
                        "covered_components": ["Incident logging"],
                        "uncovered_components": ["6-hour notification SLA"],
                        "supporting_evidence": [
                            {
                                "policy_id": c_ctrl.policy_id,
                                "chunk_id": ctrl_chunk.id,
                                "section_reference": "CTRL-IR-06",
                                "relevant_quotation": "Hallucinated 2-hour reporting claim not in control text",
                            }
                        ],
                        "uncertainties": [],
                        "conflicting_evidence": ["24 hours exceeds 6 hour limit"],
                        "mapping_notes": [],
                    }
                ),
                usage_metadata=None,
            )

    svc2 = LLMService(
        settings=settings,
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_Phase2Models()),
        ),
        cache=None,
    )
    run2 = run_policy_mapping(
        document_id=doc_id,
        db_path=db_path,
        vector_store=store,
        embedding_provider=emb,
        llm_service=svc2,
    )
    assert run2.status == PipelineRunStatus.COMPLETED
    assert run2.obligations_skipped_existing == 1
    assert run2.obligations_processed == 1
    assert run2.evidence_verification_failures == 1

    o2_maps = policy_repo.get_mappings_by_obligation(o2_id, current_only=True, db_path=db_path)
    assert len(o2_maps) == 1
    assert o2_maps[0].requires_review is True
    assert o2_maps[0].evidence_verification_status == EvidenceVerificationStatus.UNVERIFIED

    # Phase 3: Re-run with force_reprocess=True updates existing mappings cleanly
    run3 = run_policy_mapping(
        document_id=doc_id,
        force_reprocess=True,
        db_path=db_path,
        vector_store=store,
        embedding_provider=emb,
        llm_service=svc2,
    )
    assert run3.status == PipelineRunStatus.COMPLETED
    assert run3.obligations_skipped_existing == 0
    assert run3.obligations_processed == 2

    # Pipeline run details JSON is persisted in pipeline_runs
    latest_run = doc_repo.get_latest_pipeline_run(doc_id, "POLICY_MAPPING", db_path=db_path)
    assert latest_run is not None
    assert latest_run.details_json is not None
    details = json.loads(latest_run.details_json)
    assert details["obligations_processed"] == 2

    # Also test policy version update + index consistency check
    ingest_policy_document(
        b"1. Information Security Governance v2\n"
        b"Board and Risk Committee approve policy semi-annually.",
        file_name="infosec_v2.txt",
        title="Enterprise InfoSec Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    inconsistent = store.check_consistency(db_path=db_path)
    assert not inconsistent.is_consistent
    assert len(inconsistent.stale_chunk_ids) == 1
    assert get_policy_index_consistency(db_path=db_path).sqlite_active_chunks >= 2
