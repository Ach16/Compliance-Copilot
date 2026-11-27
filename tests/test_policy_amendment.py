"""Tests for Stage 8 policy amendment drafting and safety validations."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from config.settings import PROJECT_ROOT, load_settings
from core.llm import GeminiLLMClient, LLMService
from core.policy_amendment import draft_policy_amendments_for_finding
from core.policy_ingest import ingest_policy_document
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    AmendmentGenerationStatus,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    CoverageStatus,
    DocumentCreate,
    EvidenceVerificationStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PolicyAmendmentType,
    SeverityLevel,
)
from utils.exceptions import ValidationError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _llm_service(monkeypatch: pytest.MonkeyPatch, payloads: list[str | Exception]) -> LLMService:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaAmendMockKey123")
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


def _seed(
    db_path: Path,
    policies_dir: Path,
    *,
    finding_status: FindingStatus = FindingStatus.PARTIAL,
    citation_status: CitationStatus = CitationStatus.EXACT_MATCH,
    with_policy: bool = True,
):
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Governance Circular",
            authority=Authority.RBI,
            file_name="rbi_gov.pdf",
            file_path="data/circulars/rbi_gov.pdf",
            file_hash=f"h-am-{finding_status.value}-{citation_status.value}-{with_policy}",
        ),
        db_path=db_path,
    )
    cl = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="4.2",
            clause_text="Review security policy annually with Board sign-off.",
            page_number=2,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=cl.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Review security policy annually with Board approval.",
                    applicability_status=ApplicabilityStatus.EXPLICIT,
                    source_quote="Review security policy annually with Board sign-off.",
                ),
                citation_status,
                1.0 if citation_status == CitationStatus.EXACT_MATCH else 0.3,
                2,
            )
        ],
        db_path=db_path,
    )[0]

    pol_id: str | None = None
    stored_path: str | None = None
    if with_policy:
        pol_res = ingest_policy_document(
            b"1. Review Governance\nThe InfoSec policy shall be reviewed periodically by CISO.",
            file_name="infosec_orig.txt",
            title="InfoSec Policy",
            db_path=db_path,
            policies_dir=policies_dir,
        )
        pol_id = pol_res.policy_id
        stored_path = pol_res.stored_file_path
        assert pol_id
        policy_repo.insert_obligation_policy_mapping(
            ObligationPolicyMappingCreate(
                obligation_id=obl.id,
                policy_id=pol_id,
                section_reference="1",
                similarity_score=0.91,
                coverage_status=CoverageStatus.PARTIAL_COVERAGE,
                evidence_quote="The InfoSec policy shall be reviewed periodically by CISO.",
                evidence_verification_status=EvidenceVerificationStatus.EXACT_MATCH,
                evidence_similarity_score=1.0,
            ),
            db_path=db_path,
        )

    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl.id,
            status=finding_status,
            severity=SeverityLevel.HIGH,
            severity_score=40,
            gap_description="Periodic wording lacks annual Board sign-off requirement.",
        ),
        db_path=db_path,
    )
    return finding.id, obl.id, pol_id, stored_path


def test_modify_existing_add_clause_and_new_policy_section_keep_source_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "amend.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    fid, oid, pid, orig_file = _seed(db_path, policies_dir, with_policy=True)
    assert pid and orig_file
    orig_bytes = Path(orig_file).read_bytes()

    payload = json.dumps(
        {
            "amendments": [
                {
                    "amendment_title": "Specify Annual Board Sign-Off",
                    "amendment_type": "MODIFY_EXISTING_CLAUSE",
                    "target_policy_id": pid,
                    "target_section": "1. Review Governance",
                    "existing_wording": "The InfoSec policy shall be reviewed periodically by CISO.",
                    "proposed_wording": "The InfoSec policy shall be reviewed at least annually by the CISO and approved by the Board.",
                    "amendment_rationale": "Replaces vague 'periodically' with mandatory annual Board sign-off.",
                    "regulatory_reference": "RBI Governance Circular | Clause 4.2",
                    "evidence_references": [oid, pid],
                    "assumptions": [],
                    "review_notes": "Confirm alignment with Board charter.",
                    "generation_status": "Draft",
                },
                {
                    "amendment_title": "Add Review Evidence Retention Clause",
                    "amendment_type": "ADD_CLAUSE",
                    "target_policy_id": pid,
                    "target_section": "1. Review Governance",
                    "existing_wording": None,
                    "proposed_wording": "Documented minutes of each annual Board review shall be retained for audit.",
                    "amendment_rationale": "Adds audit traceability clause.",
                    "regulatory_reference": "RBI Governance Circular | Clause 4.2",
                    "evidence_references": [oid],
                    "assumptions": [],
                    "review_notes": None,
                    "generation_status": "Draft",
                },
            ],
            "generation_summary": "Drafted two targeted policy modifications.",
        }
    )
    res = draft_policy_amendments_for_finding(
        fid, db_path=db_path, llm_service=_llm_service(monkeypatch, [payload])
    )
    assert res.generation_status == AmendmentGenerationStatus.DRAFT
    assert len(res.amendments) == 2
    assert res.amendments[0].amendment_type == PolicyAmendmentType.MODIFY_EXISTING_CLAUSE
    assert res.amendments[1].amendment_type == PolicyAmendmentType.ADD_CLAUSE
    # Source policy file on disk & DB remain completely untouched!
    assert Path(orig_file).read_bytes() == orig_bytes

    # NO_POLICY with repository_complete=True produces NEW_POLICY_SECTION cleanly
    fid_new, oid_new, _, _ = _seed(
        db_path, policies_dir, finding_status=FindingStatus.NO_POLICY, with_policy=False
    )
    new_sec_payload = json.dumps(
        {
            "amendments": [
                {
                    "amendment_title": "Create Annual InfoSec Governance Section",
                    "amendment_type": "NEW_POLICY_SECTION",
                    "target_policy_id": None,
                    "target_section": "Information Security Governance",
                    "existing_wording": None,
                    "proposed_wording": "The organization shall establish a Board-approved InfoSec policy reviewed annually.",
                    "amendment_rationale": "No existing policy covers this regulatory obligation.",
                    "regulatory_reference": "Clause 4.2",
                    "evidence_references": [oid_new],
                    "assumptions": ["New standalone section subject to Board charter approval."],
                    "review_notes": "Review by Legal & Compliance required.",
                    "generation_status": "Draft",
                }
            ],
            "generation_summary": "Created new policy section draft.",
        }
    )
    res_new = draft_policy_amendments_for_finding(
        fid_new,
        repository_complete=True,
        db_path=db_path,
        llm_service=_llm_service(monkeypatch, [new_sec_payload]),
    )
    assert res_new.amendments[0].amendment_type == PolicyAmendmentType.NEW_POLICY_SECTION
    assert res_new.amendments[0].target_policy_id is None


def test_amendment_manual_review_compliant_skip_and_unknown_target_policy_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "amend_guards.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    # Unverified citation -> MANUAL_REVIEW_REQUIRED without calling Gemini
    fid_unv, _, _, _ = _seed(
        db_path,
        policies_dir,
        finding_status=FindingStatus.MANUAL_CHECK,
        citation_status=CitationStatus.UNVERIFIED,
        with_policy=False,
    )
    res_unv = draft_policy_amendments_for_finding(
        fid_unv,
        db_path=db_path,
        llm_service=_llm_service(monkeypatch, [AssertionError("Should not invoke LLM")]),
    )
    assert res_unv.generation_status == AmendmentGenerationStatus.MANUAL_REVIEW_REQUIRED
    assert res_unv.llm_used is False

    # Compliant -> NO_AMENDMENT_REQUIRED without calling Gemini
    fid_ok, _, _, _ = _seed(
        db_path, policies_dir, finding_status=FindingStatus.COMPLIANT, with_policy=False
    )
    res_ok = draft_policy_amendments_for_finding(
        fid_ok,
        db_path=db_path,
        llm_service=_llm_service(monkeypatch, [AssertionError("Should not invoke LLM")]),
    )
    assert res_ok.generation_status == AmendmentGenerationStatus.NO_AMENDMENT_REQUIRED

    # Unknown target_policy_id from Gemini rejected with ValidationError
    fid_bad, oid_bad, _, _ = _seed(db_path, policies_dir, with_policy=True)
    bad_pol_payload = json.dumps(
        {
            "amendments": [
                {
                    "amendment_title": "Hallucinated Target",
                    "amendment_type": "MODIFY_EXISTING_CLAUSE",
                    "target_policy_id": "00000000-0000-4000-8000-000000009999",
                    "target_section": "1",
                    "proposed_wording": "Some drafted text.",
                    "amendment_rationale": "Some rationale.",
                    "evidence_references": [oid_bad],
                }
            ],
            "generation_summary": "Invalid target policy ID.",
        }
    )
    with pytest.raises(ValidationError, match="unknown target_policy_id"):
        draft_policy_amendments_for_finding(
            fid_bad,
            db_path=db_path,
            llm_service=_llm_service(monkeypatch, [bad_pol_payload]),
        )
