"""End-to-end integration tests for Stage 8 Corrective Action & Amendment Pipeline."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.action_generation_pipeline import get_document_action_view_data, run_action_generation
from core.ingest import IngestionStatus, ingest_regulatory_pdf
from core.llm import GeminiLLMClient, LLMService
from core.policy_ingest import get_chunks_for_policy, ingest_policy_document
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ActionGenerationStatus,
    Authority,
    CitationStatus,
    CoverageStatus,
    DeadlineType,
    EvidenceVerificationStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PipelineRunStatus,
    PolicyAmendmentType,
    ReviewPriorityLevel,
    ReviewState,
    SeverityLevel,
)

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _seed_stage7_findings(db_path: Path, circulars_dir: Path, policies_dir: Path) -> dict[str, Any]:
    pdf_path = circulars_dir.parent / "reg_s8.pdf"
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text(
        (50, 72),
        "1.1 Retention Control\n"
        "Maintain audit logs for 5 years.\n"
        "1.2 Incident Notification\n"
        "Notify regulator within 6 hours by 2027-09-30.\n"
        "1.3 Unverified Statement\n"
        "Requires verification before action.\n"
        "1.4 Covered Policy\n"
        "Already documented cleanly.\n",
    )
    doc.save(str(pdf_path))
    doc.close()

    ing = ingest_regulatory_pdf(
        pdf_path,
        title="RBI Stage 8 Circular",
        authority=Authority.RBI,
        db_path=db_path,
        circulars_dir=circulars_dir,
    )
    assert ing.ingestion_status == IngestionStatus.SUCCESS and ing.document_id
    clauses = clause_repo.get_clauses_by_document(ing.document_id, db_path=db_path)
    by_num = {c.clause_number: c for c in clauses}

    o1, o2, o3, o4 = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=by_num["1.1"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Maintain audit logs for 5 years.",
                    responsible_function="Information Security Manager",
                    source_quote="Maintain audit logs for 5 years.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
            (
                ObligationCreate(
                    clause_id=by_num["1.2"].id,
                    obligation_type=ObligationType.REPORTING,
                    requirement="Notify regulator within 6 hours by 2027-09-30.",
                    deadline_type=DeadlineType.FIXED_DATE,
                    deadline_date="2027-09-30",
                    responsible_function="Chief Compliance Officer",
                    source_quote="Notify regulator within 6 hours by 2027-09-30.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
            (
                ObligationCreate(
                    clause_id=by_num["1.3"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Requires verification before action.",
                    source_quote="Not found verbatim.",
                ),
                CitationStatus.UNVERIFIED,
                0.3,
                1,
            ),
            (
                ObligationCreate(
                    clause_id=by_num["1.4"].id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Already documented cleanly.",
                    source_quote="Already documented cleanly.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            ),
        ],
        db_path=db_path,
    )

    pol = ingest_policy_document(
        b"1. Audit Logging\nSystem retains security logs for 1 year only.",
        file_name="audit_log_policy.txt",
        title="Audit Log Standard",
        department="IT Security",
        owner_role="Information Security Manager",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert pol.policy_id
    chk = get_chunks_for_policy(pol.policy_id, db_path=db_path)[0]
    policy_repo.insert_obligation_policy_mapping(
        ObligationPolicyMappingCreate(
            obligation_id=o1.id,
            policy_id=pol.policy_id,
            chunk_id=chk.id,
            section_reference="1",
            similarity_score=0.9,
            coverage_status=CoverageStatus.PARTIAL_COVERAGE,
            evidence_quote="System retains security logs for 1 year only.",
            evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
            evidence_similarity_score=1.0,
        ),
        db_path=db_path,
    )

    f1 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=o1.id,
            status=FindingStatus.PARTIAL,
            severity=SeverityLevel.HIGH,
            severity_score=45,
            review_priority=2,
            review_priority_level=ReviewPriorityLevel.NORMAL,
            missing_requirements=["5-year policy retention clause"],
            gap_description="Policy specifies 1 year instead of 5 years.",
        ),
        db_path=db_path,
    )
    f2 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=o2.id,
            status=FindingStatus.NO_POLICY,
            severity=SeverityLevel.CRITICAL,
            severity_score=65,
            review_priority=2,
            review_priority_level=ReviewPriorityLevel.NORMAL,
            missing_requirements=["6-hour incident reporting SOP"],
            gap_description="No incident reporting policy exists.",
        ),
        db_path=db_path,
    )
    f3 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=o3.id,
            status=FindingStatus.MANUAL_CHECK,
            severity=SeverityLevel.MEDIUM,
            severity_score=30,
            review_priority=5,
            review_priority_level=ReviewPriorityLevel.HIGH,
            ambiguity_flag=True,
            uncertainties=["Citation status UNVERIFIED."],
        ),
        db_path=db_path,
    )
    f4 = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=o4.id,
            status=FindingStatus.COMPLIANT,
            severity=SeverityLevel.LOW,
            severity_score=0,
        ),
        db_path=db_path,
    )
    return {
        "doc_id": ing.document_id,
        "pol_id": pol.policy_id,
        "o1": o1.id,
        "o2": o2.id,
        "f1": f1.id,
        "f2": f2.id,
        "f3": f3.id,
        "f4": f4.id,
    }


def test_end_to_end_mixed_eligibility_partial_failure_retry_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "act_pipe.db"
    circulars_dir = tmp_path / "circulars"
    policies_dir = tmp_path / "policies"
    circulars_dir.mkdir(parents=True, exist_ok=True)
    initialize_database(db_path=db_path)

    s = _seed_stage7_findings(db_path, circulars_dir, policies_dir)
    doc_id = s["doc_id"]

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaStage8PipeMockKey99")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "0")
    monkeypatch.setenv("LLM_CACHE_ENABLED", "false")
    settings = load_settings(env_file=_NONEXISTENT_ENV)

    llm_calls: list[str] = []

    class _Phase1Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            prompt = str(kwargs.get("contents", ""))
            llm_calls.append(prompt)
            # Manual check (f3) & Compliant (f4) must NEVER reach Gemini!
            assert "Requires verification before action" not in prompt
            assert "Already documented cleanly" not in prompt

            if "Audit Log Standard" in prompt and "Allowed Policy / Control IDs" in prompt:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "finding_id": s["f1"],
                            "generation_status": "Draft",
                            "actions": [
                                {
                                    "action_title": "Amend Audit Log Retention Clause",
                                    "action_description": "Update Audit Log Standard to require 5-year retention.",
                                    "reason": "Fixes 1-year vs 5-year gap.",
                                    "remediation_type": "Policy Update",
                                    "department": "IT Security",
                                    "owner_role": "Information Security Manager",
                                    "priority": "HIGH",
                                    "dependencies": [],
                                    "verification_criteria": "Updated policy published.",
                                    "source_obligation_ids": [s["o1"]],
                                    "source_policy_ids": [s["pol_id"]],
                                }
                            ],
                            "assumptions": [],
                            "generation_summary": "Action plan for f1.",
                        }
                    ),
                    usage_metadata=None,
                )
            if "Amendment Version:" in prompt and s["f1"] in prompt:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "amendments": [
                                {
                                    "amendment_title": "Set 5-Year Audit Log Retention",
                                    "amendment_type": "MODIFY_EXISTING_CLAUSE",
                                    "target_policy_id": s["pol_id"],
                                    "target_section": "1",
                                    "existing_wording": "System retains security logs for 1 year only.",
                                    "proposed_wording": "System shall retain security logs for at least 5 years.",
                                    "amendment_rationale": "Matches 5-year regulatory mandate.",
                                    "regulatory_reference": "Clause 1.1",
                                    "evidence_references": [s["o1"], s["pol_id"]],
                                    "assumptions": [],
                                    "review_notes": "Review storage cost impact.",
                                    "generation_status": "Draft",
                                }
                            ],
                            "generation_summary": "Amendment drafted for f1.",
                        }
                    ),
                    usage_metadata=None,
                )
            # Fail f2 in Phase 1
            raise RuntimeError("Transient error while generating actions for f2")

    svc1 = LLMService(
        settings=settings,
        client=GeminiLLMClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            client=SimpleNamespace(models=_Phase1Models()),
        ),
        cache=None,
    )
    run1 = run_action_generation(
        document_id=doc_id,
        repository_complete=True,
        reference_date=date(2027, 2, 1),
        db_path=db_path,
        llm_service=svc1,
        settings=settings,
    )
    assert run1.status == PipelineRunStatus.PARTIALLY_COMPLETED
    assert run1.findings_processed == 2  # f1 + f3 (deferred manual review persisted)
    assert run1.findings_skipped_ineligible == 1  # f4 Compliant skipped
    assert run1.manual_review_deferred_count == 1  # f3
    assert len(run1.failed_findings) == 1  # f2
    assert run1.actions_created == 2
    assert run1.amendments_created == 2  # f1 draft + f3 manual_review_required draft

    # Phase 2: Retry -> skips f1, f3, f4 cleanly; succeeds on f2!
    class _Phase2Models:
        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            prompt = str(kwargs.get("contents", ""))
            if "Amendment Version:" in prompt:
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "amendments": [
                                {
                                    "amendment_title": "Create 6-Hour Incident Notification Section",
                                    "amendment_type": "NEW_POLICY_SECTION",
                                    "target_policy_id": None,
                                    "target_section": "Regulatory Incident Reporting",
                                    "existing_wording": None,
                                    "proposed_wording": "Material cyber incidents shall be reported within 6 hours.",
                                    "amendment_rationale": "Addresses missing incident reporting policy.",
                                    "regulatory_reference": "Clause 1.2",
                                    "evidence_references": [s["o2"]],
                                    "assumptions": [],
                                    "review_notes": "Confirm escalation matrix.",
                                    "generation_status": "Draft",
                                }
                            ],
                            "generation_summary": "New section draft for f2.",
                        }
                    ),
                    usage_metadata=None,
                )
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "finding_id": s["f2"],
                        "generation_status": "Draft",
                        "actions": [
                            {
                                "action_title": "Establish 6-Hour Reporting SOP",
                                "action_description": "Create incident escalation procedure for 6-hour regulatory notification.",
                                "reason": "Mandatory reporting deadline gap.",
                                "remediation_type": "Policy Update",
                                "department": "Compliance",
                                "owner_role": "Chief Compliance Officer",
                                "priority": "URGENT",
                                "dependencies": [],
                                "verification_criteria": "Published SOP and tabletop test report.",
                                "source_obligation_ids": [s["o2"]],
                                "source_policy_ids": [],
                            }
                        ],
                        "assumptions": [],
                        "generation_summary": "Action plan for f2.",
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
    run2 = run_action_generation(
        document_id=doc_id,
        repository_complete=True,
        reference_date=date(2027, 2, 1),
        db_path=db_path,
        llm_service=svc2,
        settings=settings,
    )
    assert run2.status == PipelineRunStatus.COMPLETED
    assert run2.findings_skipped_existing == 2  # f1 & f3 reused idempotently!
    assert run2.findings_skipped_ineligible == 1  # f4 skipped
    assert run2.findings_processed == 1  # f2 completed!

    f2_actions = action_repo.get_actions_by_finding(s["f2"], current_only=True, db_path=db_path)
    assert len(f2_actions) == 1
    assert f2_actions[0].suggested_due_date == "2027-09-30"
    assert f2_actions[0].assigned_owner is None
    assert f2_actions[0].approved_due_date is None

    # All findings remain PENDING!
    for f in finding_repo.get_findings_by_document(doc_id, db_path=db_path):
        assert f.review_state == ReviewState.PENDING

    latest_run = doc_repo.get_latest_pipeline_run(doc_id, "ACTION_GENERATION", db_path=db_path)
    assert latest_run is not None and latest_run.details_json is not None

    view_data = get_document_action_view_data(doc_id, db_path=db_path)
    assert len(view_data["actions"]) == 3
    assert len(view_data["amendments"]) == 3
    assert any(am.amendment_type == PolicyAmendmentType.NEW_POLICY_SECTION for am in view_data["amendments"])
