"""Offline unit tests for Stage 7 semantic & deterministic gap analysis engine."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.gap import analyze_obligation_gap
from core.llm import GeminiLLMClient, LLMService
from core.policy_ingest import get_chunks_for_policy, ingest_control_entry, ingest_policy_document
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    CoverageStatus,
    DocumentCreate,
    EvidenceVerificationStatus,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
)

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _llm_service(monkeypatch: pytest.MonkeyPatch, payloads: list[str | Exception]) -> LLMService:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaGapMockKey12345")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "false")
    settings = load_settings(env_file=_NONEXISTENT_ENV)
    idx = {"i": 0}

    class _FakeModels:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            i = idx["i"]
            idx["i"] += 1
            val = payloads[min(i, len(payloads) - 1)]
            if isinstance(val, Exception):
                raise val
            return SimpleNamespace(text=val, usage_metadata=None)

    return LLMService(
        settings=settings,
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_FakeModels()),
        ),
        cache=None,
    )


def _seed_obligation(
    db_path: Path,
    *,
    requirement: str = "Establish a board-approved information security policy and review it annually.",
    citation_status: CitationStatus = CitationStatus.EXACT_MATCH,
    applicability_status: ApplicabilityStatus = ApplicabilityStatus.EXPLICIT,
    ambiguity_flag: bool = False,
) -> str:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI InfoSec Master Direction",
            authority=Authority.RBI,
            file_name="rbi_infosec.pdf",
            file_path="data/circulars/rbi_infosec.pdf",
            file_hash=f"hash-{abs(hash(requirement))}",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="4.1",
            clause_text=requirement,
            page_number=3,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement=requirement,
                    regulatory_action="Establish policy and conduct annual Board review",
                    applicable_entity="Regulated Entity",
                    applicability_status=applicability_status,
                    source_quote=requirement,
                    source_page_number=3,
                    ambiguity_flag=ambiguity_flag,
                ),
                citation_status,
                1.0 if citation_status == CitationStatus.EXACT_MATCH else 0.5,
                3,
            )
        ],
        db_path=db_path,
    )[0]
    return obl.id


def _map_two_collective_policies(db_path: Path, policies_dir: Path, obl_id: str, ev_status: EvidenceVerificationStatus = EvidenceVerificationStatus.EXACT_MATCH) -> None:
    p1 = ingest_policy_document(
        b"1. Information Security Policy\nThe enterprise maintains a formal Information Security Policy approved by the Board of Directors.",
        file_name="policy_doc.txt",
        title="Enterprise InfoSec Policy",
        department="InfoSec",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    c1 = ingest_control_entry(
        control_id="CTRL-GOV-01",
        title="Annual Board Review Control",
        description="The CISO conducts an annual policy review every Q4 and submits minutes to the Board.",
        department="InfoSec",
        db_path=db_path,
    )
    assert p1.policy_id and c1.policy_id
    chk1 = get_chunks_for_policy(p1.policy_id, db_path=db_path)[0]
    chk2 = get_chunks_for_policy(c1.policy_id, db_path=db_path)[0]

    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl_id,
            policy_id=p1.policy_id,
            chunk_id=chk1.id,
            policy_version=1,
            section_reference="1",
            source_page_number=1,
            similarity_score=0.93,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="The enterprise maintains a formal Information Security Policy approved by the Board of Directors.",
            evidence_verification_status=ev_status,
            evidence_similarity_score=1.0 if ev_status == EvidenceVerificationStatus.EXACT_MATCH else 0.4,
            mapping_reason="Policy covers creation and Board approval.",
        ),
        db_path=db_path,
    )
    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl_id,
            policy_id=c1.policy_id,
            chunk_id=chk2.id,
            policy_version=1,
            section_reference="CTRL-GOV-01",
            similarity_score=0.89,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="The CISO conducts an annual policy review every Q4 and submits minutes to the Board.",
            evidence_verification_status=ev_status,
            evidence_similarity_score=1.0 if ev_status == EvidenceVerificationStatus.EXACT_MATCH else 0.4,
            mapping_reason="Control covers annual review.",
        ),
        db_path=db_path,
    )


def test_multiple_policies_collectively_cover_obligation_yields_compliant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "collective.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    obl_id = _seed_obligation(db_path)
    _map_two_collective_policies(db_path, policies_dir, obl_id)

    payload = json.dumps(
        {
            "components": [
                {
                    "component_id": "COMP-1",
                    "requirement_text": "Establish a board-approved information security policy",
                    "component_type": "CORE_REQUIREMENT",
                    "coverage_status": "COVERED",
                    "supporting_evidence_ids": ["EV-1"],
                    "gap_description": None,
                    "reasoning": "EV-1 confirms formal Information Security Policy with Board approval.",
                    "uncertainty_reason": None,
                },
                {
                    "component_id": "COMP-2",
                    "requirement_text": "Review it annually",
                    "component_type": "TIMING_FREQUENCY",
                    "coverage_status": "COVERED",
                    "supporting_evidence_ids": ["EV-2"],
                    "gap_description": None,
                    "reasoning": "EV-2 confirms annual Q4 CISO review submitted to Board.",
                    "uncertainty_reason": None,
                },
            ],
            "overall_explanation": "Policy and control collectively document all components.",
            "missing_requirements": [],
            "partial_requirements": [],
            "contradictions": [],
            "uncertainties": [],
            "analysis_notes": [],
        }
    )
    svc = _llm_service(monkeypatch, [payload])

    res = analyze_obligation_gap(obl_id, db_path=db_path, llm_service=svc)
    assert res.overall_status == FindingStatus.COMPLIANT
    assert res.severity_assessment.severity_score == 0
    assert len(res.evidence_records) >= 3


def test_partial_coverage_conflicting_evidence_and_no_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "partial_conflict.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    obl_id = _seed_obligation(db_path)
    _map_two_collective_policies(db_path, policies_dir, obl_id)

    partial_payload = json.dumps(
        {
            "components": [
                {
                    "component_id": "COMP-1",
                    "requirement_text": "Establish policy",
                    "component_type": "CORE_REQUIREMENT",
                    "coverage_status": "COVERED",
                    "supporting_evidence_ids": ["EV-1"],
                    "gap_description": None,
                    "reasoning": "Covered by EV-1.",
                    "uncertainty_reason": None,
                },
                {
                    "component_id": "COMP-2",
                    "requirement_text": "Review annually",
                    "component_type": "TIMING_FREQUENCY",
                    "coverage_status": "NOT_COVERED",
                    "supporting_evidence_ids": [],
                    "gap_description": "Internal policy sets triennial review instead of annual.",
                    "reasoning": "Contradicts annual cadence.",
                    "uncertainty_reason": None,
                },
            ],
            "overall_explanation": "Policy establishes document but contradicts annual frequency.",
            "missing_requirements": ["Annual policy review cadence"],
            "partial_requirements": [],
            "contradictions": ["Triennial review in policy conflicts with annual requirement"],
            "uncertainties": [],
            "analysis_notes": [],
        }
    )
    svc = _llm_service(monkeypatch, [partial_payload])
    partial_res = analyze_obligation_gap(obl_id, db_path=db_path, llm_service=svc)
    assert partial_res.overall_status == FindingStatus.PARTIAL
    assert partial_res.severity_assessment.score_breakdown["evidence_quality"] == 10

    # All components NOT_COVERED yields NON_COMPLIANT
    none_payload = json.dumps(
        {
            "components": [
                {
                    "component_id": "COMP-1",
                    "requirement_text": "Establish policy",
                    "component_type": "CORE_REQUIREMENT",
                    "coverage_status": "NOT_COVERED",
                    "supporting_evidence_ids": [],
                    "gap_description": "Policy does not address obligation.",
                    "reasoning": "Neither EV-1 nor EV-2 addresses this scope.",
                    "uncertainty_reason": None,
                }
            ],
            "overall_explanation": "Retrieved documents do not cover the requirement.",
            "missing_requirements": ["Establish policy"],
            "partial_requirements": [],
            "contradictions": [],
            "uncertainties": [],
            "analysis_notes": [],
        }
    )
    svc2 = _llm_service(monkeypatch, [none_payload])
    none_res = analyze_obligation_gap(obl_id, db_path=db_path, llm_service=svc2)
    assert none_res.overall_status == FindingStatus.NON_COMPLIANT


def test_unverified_citation_unverified_policy_quote_and_unsupported_id_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "escalation.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    # 1. Unverified regulatory citation routes straight to MANUAL_CHECK without LLM call
    unver_cit_id = _seed_obligation(
        db_path,
        requirement="Unverified regulatory requirement.",
        citation_status=CitationStatus.UNVERIFIED,
    )
    svc_never = _llm_service(monkeypatch, [AssertionError("LLM should not run for unverified citation")])
    res_cit = analyze_obligation_gap(unver_cit_id, db_path=db_path, llm_service=svc_never)
    assert res_cit.overall_status == FindingStatus.MANUAL_CHECK
    assert res_cit.llm_used is False
    assert res_cit.priority_assessment.priority_factors["unverified_regulatory_citation"] == 3

    # 2. Exact citation + UNVERIFIED policy quote cannot establish COMPLIANT
    unver_pol_obl = _seed_obligation(
        db_path,
        requirement="Exact citation with unverified policy quotation.",
    )
    _map_two_collective_policies(
        db_path, policies_dir, unver_pol_obl, ev_status=EvidenceVerificationStatus.UNVERIFIED
    )
    claim_covered = json.dumps(
        {
            "components": [
                {
                    "component_id": "COMP-1",
                    "requirement_text": "Exact citation with unverified policy quotation",
                    "component_type": "CORE_REQUIREMENT",
                    "coverage_status": "COVERED",
                    "supporting_evidence_ids": ["EV-1"],
                    "gap_description": None,
                    "reasoning": "Cites EV-1.",
                    "uncertainty_reason": None,
                }
            ],
            "overall_explanation": "Claims covered.",
            "missing_requirements": [],
            "partial_requirements": [],
            "contradictions": [],
            "uncertainties": [],
            "analysis_notes": [],
        }
    )
    svc_cov = _llm_service(monkeypatch, [claim_covered])
    res_pol = analyze_obligation_gap(unver_pol_obl, db_path=db_path, llm_service=svc_cov)
    assert res_pol.overall_status == FindingStatus.MANUAL_CHECK
    assert res_pol.priority_assessment.priority_factors["unverified_policy_evidence"] == 3

    # 3. Fabricated EV-999 ID is rejected and downgraded to MANUAL_CHECK
    exact_obl = _seed_obligation(db_path, requirement="Unsupported evidence ID rejection check.")
    _map_two_collective_policies(
        db_path, policies_dir, exact_obl, ev_status=EvidenceVerificationStatus.EXACT_MATCH
    )
    bad_ref_payload = json.dumps(
        {
            "components": [
                {
                    "component_id": "COMP-1",
                    "requirement_text": "Requirement",
                    "component_type": "CORE_REQUIREMENT",
                    "coverage_status": "COVERED",
                    "supporting_evidence_ids": ["EV-999"],
                    "gap_description": None,
                    "reasoning": "Hallucinated ID.",
                    "uncertainty_reason": None,
                }
            ],
            "overall_explanation": "Claims covered with bad ID.",
            "missing_requirements": [],
            "partial_requirements": [],
            "contradictions": [],
            "uncertainties": [],
            "analysis_notes": [],
        }
    )
    svc_bad = _llm_service(monkeypatch, [bad_ref_payload])
    res_bad = analyze_obligation_gap(exact_obl, db_path=db_path, llm_service=svc_bad)
    assert res_bad.has_unsupported_evidence_ref is True
    assert res_bad.overall_status == FindingStatus.MANUAL_CHECK


def test_no_evidence_and_uncertain_applicability_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "repo_state.db"
    initialize_database(db_path=db_path)

    obl_id = _seed_obligation(
        db_path,
        requirement="Applicability uncertain obligation.",
        applicability_status=ApplicabilityStatus.UNKNOWN,
    )
    svc_never = _llm_service(monkeypatch, [AssertionError("No LLM call needed without policy evidence")])

    incomplete = analyze_obligation_gap(
        obl_id, repository_complete=False, db_path=db_path, llm_service=svc_never
    )
    assert incomplete.overall_status == FindingStatus.MANUAL_CHECK

    complete = analyze_obligation_gap(
        obl_id, repository_complete=True, db_path=db_path, llm_service=svc_never
    )
    assert complete.overall_status == FindingStatus.NO_POLICY
