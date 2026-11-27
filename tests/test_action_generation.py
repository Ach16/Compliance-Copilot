"""Tests for Stage 8 Gemini-backed corrective action generation and error handling."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.actions import generate_actions_for_finding
from core.llm import GeminiLLMClient, LLMService
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ActionGenerationStatus,
    ActionStatus,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    CoverageStatus,
    DeadlineType,
    DocumentCreate,
    EvidenceVerificationStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PolicyCreate,
    PolicySourceType,
    ReviewPriorityLevel,
    SeverityLevel,
)
from utils.exceptions import LLMProviderError, ValidationError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _llm_service(monkeypatch: pytest.MonkeyPatch, payloads: list[str | Exception]) -> LLMService:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaActGenMockKey123")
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


def _seed_partial_finding(db_path: Path) -> tuple[str, str, str]:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="DPDP Compliance Rules",
            authority=Authority.MEITY,
            file_name="dpdp.pdf",
            file_path="data/circulars/dpdp.pdf",
            file_hash="hash-act-gen-1",
        ),
        db_path=db_path,
    )
    cl = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="8.3",
            clause_text="Retain data logs for 1 year and erase personal data upon consent withdrawal by 2027-06-01.",
            page_number=5,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=cl.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Erase personal data upon withdrawal and retain audit logs for 1 year.",
                    applicability_status=ApplicabilityStatus.EXPLICIT,
                    deadline_type=DeadlineType.FIXED_DATE,
                    deadline_date="2027-06-01",
                    responsible_function="Data Protection Officer",
                    source_quote="Retain data logs for 1 year and erase personal data upon consent withdrawal by 2027-06-01.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                5,
            )
        ],
        db_path=db_path,
    )[0]
    pol = policy_repo.insert_policy(
        PolicyCreate(
            source="Privacy Policy",
            title="Data Privacy Policy",
            source_type=PolicySourceType.POLICY,
            text="Users may request erasure; 1-year log retention is omitted.",
            department="Legal & Privacy",
            owner_role="Data Protection Officer",
        ),
        db_path=db_path,
    )
    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=obl.id,
            policy_id=pol.id,
            similarity_score=0.90,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="Users may request erasure; 1-year log retention is omitted.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
        ),
        db_path=db_path,
    )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=50,
            review_priority=2,
            review_priority_level=ReviewPriorityLevel.NORMAL,
            gap_description="Missing 1-year retention control and automated erasure workflow.",
            missing_requirements=["1-year log retention rule"],
            covered_components=["Consent withdrawal request channel"],
        ),
        db_path=db_path,
    )
    return finding.id, obl.id, pol.id


def test_generate_multiple_actions_and_preserve_governance_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "act_gen.db"
    initialize_database(db_path=db_path)
    fid, oid, pid = _seed_partial_finding(db_path)

    payload = json.dumps(
        {
            "finding_id": fid,
            "generation_status": "Draft",
            "actions": [
                {
                    "action_title": "Update Privacy Policy Retention Section",
                    "action_description": "Amend Data Privacy Policy to specify 1-year security log retention post-withdrawal.",
                    "reason": "Policy currently omits the mandatory 1-year log retention period.",
                    "remediation_type": "Policy Update",
                    "department": "Legal & Privacy",
                    "owner_role": "Data Protection Officer",
                    "priority": "HIGH",
                    "dependencies": [],
                    "verification_criteria": "Amended Data Privacy Policy approved and published internally.",
                    "source_obligation_ids": [oid],
                    "source_policy_ids": [pid],
                },
                {
                    "action_title": "Implement Automated Log Retention Control",
                    "action_description": "Configure SIEM retention lock for 365 days for consent withdrawal audit events.",
                    "reason": "Technical enforcement ensures logs persist for the full 1-year period.",
                    "remediation_type": "Control Implementation",
                    "department": "IT Security",
                    "owner_role": "Information Security Manager",
                    "priority": "HIGH",
                    "dependencies": ["Update Privacy Policy Retention Section"],
                    "verification_criteria": "SIEM configuration export verifying 365-day immutable retention.",
                    "source_obligation_ids": [oid],
                    "source_policy_ids": [pid],
                },
            ],
            "manual_review_reason": None,
            "assumptions": ["Assumes SIEM cluster supports 365-day retention tier."],
            "generation_summary": "Two remediation actions drafted covering policy update and SIEM control.",
        }
    )

    svc = _llm_service(monkeypatch, [payload])
    res = generate_actions_for_finding(
        fid,
        reference_date=date(2027, 1, 10),
        db_path=db_path,
        llm_service=svc,
    )
    assert res.generation_status == ActionGenerationStatus.DRAFT
    assert len(res.actions) == 2
    for act in res.actions:
        assert act.action_status == ActionStatus.DRAFT
        assert act.assigned_owner is None
        assert act.approved_due_date is None
        assert act.regulatory_deadline == "2027-06-01"
        assert act.suggested_due_date == "2027-06-01"


def test_action_generation_handles_malformed_json_timeout_and_unknown_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "act_err.db"
    initialize_database(db_path=db_path)
    fid, oid, _ = _seed_partial_finding(db_path)

    with pytest.raises(LLMProviderError):
        generate_actions_for_finding(
            fid,
            db_path=db_path,
            llm_service=_llm_service(monkeypatch, ["{not json"]),
        )

    with pytest.raises(LLMProviderError):
        generate_actions_for_finding(
            fid,
            db_path=db_path,
            llm_service=_llm_service(monkeypatch, [TimeoutError("Request timed out")]),
        )

    bad_id_payload = json.dumps(
        {
            "finding_id": fid,
            "generation_status": "Draft",
            "actions": [
                {
                    "action_title": "Hallucinated ref",
                    "action_description": "Action description",
                    "reason": "Reason",
                    "remediation_type": "Policy Update",
                    "owner_role": "Compliance Officer",
                    "priority": "NORMAL",
                    "verification_criteria": "Criteria",
                    "source_obligation_ids": [oid],
                    "source_policy_ids": ["nonexistent-pol-id"],
                }
            ],
            "generation_summary": "Bad ID test.",
        }
    )
    with pytest.raises(ValidationError, match="unknown policy ID"):
        generate_actions_for_finding(
            fid,
            db_path=db_path,
            llm_service=_llm_service(monkeypatch, [bad_id_payload]),
        )
