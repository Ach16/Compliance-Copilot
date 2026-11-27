"""Tests for Stage 8 corrective action eligibility screening rules."""

from __future__ import annotations

from pathlib import Path

from core.actions import check_action_eligibility
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.schemas import (
    ActionGenerationStatus,
    ApplicabilityStatus,
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    EvidenceVerificationStatus,
    FindingCreate,
    FindingStatus,
    ObligationCreate,
    ObligationPolicyMappingCreate,
    ObligationType,
    PolicyCreate,
    PolicySourceType,
    SeverityLevel,
)


def _seed_finding(
    db_path: Path,
    *,
    finding_status: FindingStatus,
    citation_status: CitationStatus = CitationStatus.EXACT_MATCH,
    applicability: ApplicabilityStatus = ApplicabilityStatus.EXPLICIT,
    ambiguity_flag: bool = False,
    contradictions: list[str] | None = None,
    map_policy: bool = False,
    map_ev_status: EvidenceVerificationStatus = EvidenceVerificationStatus.EXACT_MATCH,
):
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Circular",
            authority=Authority.RBI,
            file_name="rbi.pdf",
            file_path="data/circulars/rbi.pdf",
            file_hash=f"h-{finding_status.value}-{citation_status.value}-{applicability.value}-{ambiguity_flag}",
        ),
        db_path=db_path,
    )
    cl = clause_repo.insert_clause(
        ClauseCreate(document_id=doc.id, clause_number="1", clause_text="Rule text", page_number=1),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=cl.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Maintain InfoSec policy.",
                    applicability_status=applicability,
                    source_quote="Rule text",
                    ambiguity_flag=ambiguity_flag,
                ),
                citation_status,
                1.0 if citation_status == CitationStatus.EXACT_MATCH else 0.4,
                1,
            )
        ],
        db_path=db_path,
    )[0]
    mappings = []
    if map_policy:
        pol = policy_repo.insert_policy(
            PolicyCreate(source="InfoSec Policy", source_type=PolicySourceType.POLICY, text="Policy text"),
            db_path=db_path,
        )
        mappings.append(
            policy_repo.insert_obligation_policy_mapping(
                ObligationPolicyMappingCreate(
                    obligation_id=obl.id,
                    policy_id=pol.id,
                    evidence_quote="Policy text",
                    evidence_verification_status=map_ev_status,
                ),
                db_path=db_path,
            )
        )
    finding = finding_repo.insert_finding(
        FindingCreate(
            obligation_id=obl.id,
            status=finding_status,
            severity=SeverityLevel.HIGH,
            severity_score=40,
            ambiguity_flag=ambiguity_flag,
            contradictions=contradictions or [],
        ),
        db_path=db_path,
    )
    return finding, obl, mappings


def test_eligible_findings_non_compliant_partial_and_complete_no_policy(tmp_path: Path) -> None:
    db_path = tmp_path / "elig.db"
    initialize_database(db_path=db_path)

    f_nc, o_nc, m_nc = _seed_finding(db_path, finding_status=FindingStatus.NON_COMPLIANT, map_policy=True)
    res_nc = check_action_eligibility(f_nc, o_nc, m_nc, db_path=db_path)
    assert res_nc.eligible is True
    assert res_nc.generation_status == ActionGenerationStatus.DRAFT

    f_p, o_p, m_p = _seed_finding(db_path, finding_status=FindingStatus.PARTIAL, map_policy=True)
    res_p = check_action_eligibility(f_p, o_p, m_p, db_path=db_path)
    assert res_p.eligible is True

    f_np, o_np, m_np = _seed_finding(db_path, finding_status=FindingStatus.NO_POLICY, map_policy=False)
    res_np_ok = check_action_eligibility(f_np, o_np, m_np, repository_complete=True, db_path=db_path)
    assert res_np_ok.eligible is True

    res_np_incomplete = check_action_eligibility(f_np, o_np, m_np, repository_complete=False, db_path=db_path)
    assert res_np_incomplete.eligible is False
    assert res_np_incomplete.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED


def test_ineligible_manual_check_not_applicable_and_compliant(tmp_path: Path) -> None:
    db_path = tmp_path / "inelig.db"
    initialize_database(db_path=db_path)

    f_mc, o_mc, m_mc = _seed_finding(db_path, finding_status=FindingStatus.MANUAL_CHECK)
    res_mc = check_action_eligibility(f_mc, o_mc, m_mc, db_path=db_path)
    assert res_mc.eligible is False
    assert res_mc.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED

    f_unv, o_unv, m_unv = _seed_finding(
        db_path,
        finding_status=FindingStatus.PARTIAL,
        citation_status=CitationStatus.UNVERIFIED,
        map_policy=True,
    )
    assert check_action_eligibility(f_unv, o_unv, m_unv, db_path=db_path).generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED

    f_ev_unv, o_ev_unv, m_ev_unv = _seed_finding(
        db_path,
        finding_status=FindingStatus.PARTIAL,
        map_policy=True,
        map_ev_status=EvidenceVerificationStatus.UNVERIFIED,
    )
    assert check_action_eligibility(f_ev_unv, o_ev_unv, m_ev_unv, db_path=db_path).generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED

    f_na, o_na, m_na = _seed_finding(db_path, finding_status=FindingStatus.NOT_APPLICABLE)
    res_na = check_action_eligibility(f_na, o_na, m_na, db_path=db_path)
    assert res_na.eligible is False
    assert res_na.generation_status == ActionGenerationStatus.SKIPPED_NOT_APPLICABLE

    f_comp, o_comp, m_comp = _seed_finding(db_path, finding_status=FindingStatus.COMPLIANT, map_policy=True)
    res_comp = check_action_eligibility(f_comp, o_comp, m_comp, db_path=db_path)
    assert res_comp.eligible is False
    assert res_comp.generation_status == ActionGenerationStatus.SKIPPED_COMPLIANT
