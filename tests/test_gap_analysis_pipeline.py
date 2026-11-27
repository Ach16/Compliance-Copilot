"""End-to-end integration tests for Stage 7 Gap Analysis Pipeline."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.gap_analysis_pipeline import get_document_gap_view_data, run_gap_analysis
from core.ingest import IngestionStatus, ingest_regulatory_pdf
from core.llm import GeminiLLMClient, LLMService
from core.policy_ingest import get_chunks_for_policy, ingest_policy_document
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    Authority,
    CitationStatus,
    CoverageStatus,
    DeadlineType,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PipelineRunStatus,
    SeverityLevel,
)

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _seed_stage5_and_6(db_path: Path, circulars_dir: Path, policies_dir: Path) -> dict[str, Any]:
    pdf_path = circulars_dir.parent / "reg_stage7.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (50, 72),
        "1.1 Governance Policy\n"
        "Every entity shall establish a board-approved InfoSec policy.\n"
        "1.2 Cyber Incident Reporting\n"
        "Entities shall report incidents within 6 hours by 2026-01-15.\n"
        "1.3 Legacy Clause\n"
        "Unverified extracted statement for manual check.\n",
    )
    doc.save(str(pdf_path))
    doc.close()

    ing = ingest_regulatory_pdf(
        pdf_path,
        title="RBI Stage 7 Test Circular",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert ing.ingestion_status == IngestionStatus.SUCCESS and ing.document_id
    clauses = clause_repo.get_clauses_by_document(ing.document_id, db_path=db_path)
    by_num = {c.clause_number: c for c in clauses}

    o1, o2, o3 = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=by_num["1.1"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Establish a board-approved InfoSec policy.",
                    source_quote="Every entity shall establish a board-approved InfoSec policy.",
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
                    requirement="Report incidents within 6 hours by 2026-01-15.",
                    deadline_text="by 2026-01-15",
                    deadline_date="2026-01-15",
                    deadline_type=DeadlineType.FIXED_DATE,
                    source_quote="Entities shall report incidents within 6 hours by 2026-01-15.",
                    source_page_number=1,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
            (
                ObligationCreate(
                    clause_id=by_num["1.3"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Unverified extracted statement for manual check.",
                    source_quote="Fabricated unverified source quote.",
                    source_page_number=1,
                ),
                CitationStatus.UNVERIFIED,
                0.4,
                1,
            ),
        ],
        db_path=db_path,
    )

    p1 = ingest_policy_document(
        b"1. InfoSec Governance\nBoard approved the Enterprise InfoSec Policy.",
        file_name="infosec_s7.txt",
        title="Enterprise InfoSec Policy",
        department="Security",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    p2 = ingest_policy_document(
        b"2. Incident SLA\nReport security incidents within 24 hours.",
        file_name="incident_s7.txt",
        title="Incident Response Policy",
        department="SOC",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert p1.policy_id and p2.policy_id
    c1 = get_chunks_for_policy(p1.policy_id, db_path=db_path)[0]
    c2 = get_chunks_for_policy(p2.policy_id, db_path=db_path)[0]

    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=o1.id,
            policy_id=p1.policy_id,
            chunk_id=c1.id,
            policy_version=1,
            section_reference="1",
            source_page_number=1,
            similarity_score=0.95,
            coverage_status=CoverageStatus.FULL_COVERAGE,
            evidence_quote="Board approved the Enterprise InfoSec Policy.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
            mapping_reason="Direct match.",
        ),
        db_path=db_path,
    )
    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=o2.id,
            policy_id=p2.policy_id,
            chunk_id=c2.id,
            policy_version=1,
            section_reference="2",
            source_page_number=1,
            similarity_score=0.88,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="Report security incidents within 24 hours.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
            mapping_reason="24 hours exceeds 6 hours.",
            conflicting_evidence=["24h SLA exceeds 6h mandate"],
        ),
        db_path=db_path,
    )
    return {"doc_id": ing.document_id, "o1": o1.id, "o2": o2.id, "o3": o3.id}


def test_gap_pipeline_partial_failure_retry_idempotency_and_reprocessing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "gap_pipe.db"
    circulars_dir = tmp_path / "circulars"
    policies_dir = tmp_path / "policies"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)

    seeded = _seed_stage5_and_6(db_path, circulars_dir, policies_dir)
    doc_id = seeded["doc_id"]

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaGapPipeMockKey999")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "false")
    settings = load_settings(env_file=_NONEXISTENT_ENV)

    # Phase 1: o1 succeeds, o2 fails via malformed JSON, o3 handled deterministically (unverified citation)
    class _Phase1Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            prompt = str(kwargs.get("contents", ""))
            if "board-approved InfoSec policy" in prompt:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "components": [
                                {
                                    "component_id": "COMP-1",
                                    "requirement_text": "Establish a board-approved InfoSec policy",
                                    "component_type": "CORE_REQUIREMENT",
                                    "coverage_status": "COVERED",
                                    "supporting_evidence_ids": ["EV-1"],
                                    "gap_description": None,
                                    "reasoning": "EV-1 confirms Board approval of InfoSec policy.",
                                    "uncertainty_reason": None,
                                },
                                {
                                    "component_id": "COMP-2",
                                    "requirement_text": "Obtain Board approval",
                                    "component_type": "APPROVAL_GOVERNANCE",
                                    "coverage_status": "COVERED",
                                    "supporting_evidence_ids": ["EV-1"],
                                    "gap_description": None,
                                    "reasoning": "EV-1 explicitly states Board approved.",
                                    "uncertainty_reason": None,
                                },
                            ],
                            "overall_explanation": "Documented policy covers obligation components.",
                            "missing_requirements": [],
                            "partial_requirements": [],
                            "contradictions": [],
                            "uncertainties": [],
                            "analysis_notes": [],
                        }
                    ),
                    usage_metadata=None,
                )
            return SimpleNamespace(text="{malformed-json", usage_metadata=None)

    svc1 = LLMService(
        settings=settings,
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_Phase1Models()),
        ),
        cache=None,
    )
    run1 = run_gap_analysis(
        document_id=doc_id,
        reference_date=date(2026, 3, 1),
        db_path=db_path,
        llm_service=svc1,
        settings=settings,
    )
    assert run1.status == PipelineRunStatus.PARTIALLY_COMPLETED
    assert run1.obligations_processed == 2
    assert len(run1.failed_analyses) == 1
    assert run1.compliant_count == 1
    assert run1.manual_check_count == 1

    # Phase 2: Retry -> skips o1 and o3 idempotently, completes o2 (with overdue deadline -> CRITICAL)
    class _Phase2Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "components": [
                            {
                                "component_id": "COMP-1",
                                "requirement_text": "Report incidents within 6 hours",
                                "component_type": "REPORTING",
                                "coverage_status": "NOT_COVERED",
                                "supporting_evidence_ids": [],
                                "gap_description": "Internal policy requires 24 hours, breaching 6-hour limit.",
                                "reasoning": "EV-1 sets 24 hours instead of 6 hours.",
                                "uncertainty_reason": None,
                            }
                        ],
                        "overall_explanation": "Internal 24h SLA conflicts with 6h deadline.",
                        "missing_requirements": ["6-hour reporting SLA"],
                        "partial_requirements": [],
                        "contradictions": ["24h vs 6h reporting timeline"],
                        "uncertainties": [],
                        "analysis_notes": [],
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
    run2 = run_gap_analysis(
        document_id=doc_id,
        reference_date=date(2026, 3, 1),
        db_path=db_path,
        llm_service=svc2,
        settings=settings,
    )
    assert run2.status == PipelineRunStatus.COMPLETED
    assert run2.obligations_skipped_existing == 2
    assert run2.obligations_processed == 1
    assert run2.non_compliant_count == 1
    assert run2.critical_count == 1  # Reporting (+15) + ALL_MISSING (+30) + Overdue (+20) + Contradiction (+10) = 75 CRITICAL

    o2_findings = finding_repo.get_findings_by_obligation(seeded["o2"], current_only=True, db_path=db_path)
    assert len(o2_findings) == 1
    assert o2_findings[0].severity == SeverityLevel.CRITICAL
    assert o2_findings[0].status == FindingStatus.NON_COMPLIANT
    assert len(finding_repo.get_evidence_by_finding(o2_findings[0].id, db_path=db_path)) >= 2

    # Phase 3: Re-run with force_reprocess=True marks old findings historical and retains them
    run3 = run_gap_analysis(
        document_id=doc_id,
        force_reprocess=True,
        reference_date=date(2026, 3, 1),
        db_path=db_path,
        llm_service=LLMService(
            settings=settings,
            client=GeminiLLMClient(
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                client=SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: _Phase1Models().generate_content(**kw) if "board-approved InfoSec policy" in str(kw.get("contents", "")) else _Phase2Models().generate_content(**kw))),
            ),
            cache=None,
        ),
        settings=settings,
    )
    assert run3.status == PipelineRunStatus.COMPLETED
    assert run3.obligations_processed == 3
    all_o2_history = finding_repo.get_findings_by_obligation(seeded["o2"], current_only=False, db_path=db_path)
    assert len(all_o2_history) == 2
    assert sum(1 for f in all_o2_history if f.is_current) == 1

    latest_run = doc_repo.get_latest_pipeline_run(doc_id, "GAP_ANALYSIS", db_path=db_path)
    assert latest_run is not None and latest_run.details_json is not None
    details = json.loads(latest_run.details_json)
    assert details["findings_created"] == 3

    view_data = get_document_gap_view_data(doc_id, db_path=db_path)
    assert len(view_data["findings"]) == 3
