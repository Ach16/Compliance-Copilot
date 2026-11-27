"""Tests for Gemini-backed obligation-to-policy mapping evaluation (Stage 6)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ai.embeddings import EmbeddingProvider
from config.settings import PROJECT_ROOT, load_settings
from core.llm import GeminiLLMClient, LLMService
from core.policy_ingest import get_chunks_for_policy, ingest_policy_document
from core.policy_mapper import map_obligation_to_policies
from core.policy_retriever import RetrievalStatus
from core.policy_vector_store import PolicyVectorStore
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    CoverageStatus,
    DocumentCreate,
    EvidenceVerificationStatus,
    ObligationCreate,
    ObligationType,
)
from utils.exceptions import LLMProviderError

_NONEXISTENT_ENV = PROJECT_ROOT / ".env.nonexistent"


def _embedder() -> EmbeddingProvider:
    class _Model:
        def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
            return [[1.0, 0.2, 0.1] for _ in texts]

    return EmbeddingProvider(model_name="fake-bge", model_loader=lambda _: _Model())


def _llm_service(monkeypatch: pytest.MonkeyPatch, payloads: list[str | Exception]) -> LLMService:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaMapMockKey12345")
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

    client = GeminiLLMClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        client=SimpleNamespace(models=_FakeModels()),
    )
    return LLMService(settings=settings, client=client, cache=None)


def _setup_env(tmp_path: Path) -> dict[str, Any]:
    db_path = tmp_path / "mapper.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI Governance Circular",
            authority=Authority.RBI,
            file_name="rbi_gov.pdf",
            file_path="data/circulars/rbi_gov.pdf",
            file_hash="hash-m1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="3.1",
            clause_text="Every regulated entity shall establish a board-approved InfoSec policy and MFA control.",
            page_number=2,
        ),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Establish a board-approved InfoSec policy and enforce MFA for admins.",
                    regulatory_action="Approve policy and enforce MFA",
                    applicable_entity="Regulated Entity",
                    source_quote="Every regulated entity shall establish a board-approved InfoSec policy and MFA control.",
                    source_page_number=2,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                2,
            )
        ],
        db_path=db_path,
    )[0]

    p1 = ingest_policy_document(
        b"1. Governance\nThe Board reviews and approves the Information Security Policy annually.",
        file_name="infosec_policy.txt",
        title="Information Security Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    p2 = ingest_policy_document(
        b"2. Access Control\nHardware multi-factor authentication is mandatory for all administrators.",
        file_name="access_control.txt",
        title="Access Control Standard",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert p1.policy_id and p2.policy_id

    emb = _embedder()
    store = PolicyVectorStore(persist_directory=tmp_path / "chroma", use_native_probe=True)
    store.reindex_all_active_policies(embedding_provider=emb, db_path=db_path)

    c1 = get_chunks_for_policy(p1.policy_id, db_path=db_path)[0]
    c2 = get_chunks_for_policy(p2.policy_id, db_path=db_path)[0]
    return {
        "db_path": db_path,
        "obl_id": obl.id,
        "p1_id": p1.policy_id,
        "p2_id": p2.policy_id,
        "c1": c1,
        "c2": c2,
        "embedder": emb,
        "store": store,
    }


@pytest.mark.parametrize(
    "status_value",
    ["FULL_COVERAGE", "PARTIAL_COVERAGE", "NO_COVERAGE", "UNCLEAR", "NOT_APPLICABLE"],
)
def test_mapper_handles_all_five_coverage_outcomes_and_multiple_policies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status_value: str
) -> None:
    env = _setup_env(tmp_path)
    evidence = []
    if status_value in {"FULL_COVERAGE", "PARTIAL_COVERAGE"}:
        evidence = [
            {
                "policy_id": env["p1_id"],
                "chunk_id": env["c1"].id,
                "section_reference": "1.",
                "relevant_quotation": "The Board reviews and approves the Information Security Policy annually.",
            },
            {
                "policy_id": env["p2_id"],
                "chunk_id": env["c2"].id,
                "section_reference": "2.",
                "relevant_quotation": "Hardware multi-factor authentication is mandatory for all administrators.",
            },
        ]

    payload = json.dumps(
        {
            "coverage_status": status_value,
            "coverage_explanation": f"Evaluated status as {status_value}.",
            "covered_components": ["Board approval"] if evidence else [],
            "uncovered_components": ["MFA audit"] if status_value in {"PARTIAL_COVERAGE", "NO_COVERAGE"} else [],
            "supporting_evidence": evidence,
            "uncertainties": ["Review pending"] if status_value == "UNCLEAR" else [],
            "conflicting_evidence": [],
            "mapping_notes": ["Checked retrieved chunks."],
        }
    )
    svc = _llm_service(monkeypatch, [payload])

    eval_res = map_obligation_to_policies(
        env["obl_id"],
        db_path=env["db_path"],
        vector_store=env["store"],
        embedding_provider=env["embedder"],
        llm_service=svc,
    )

    assert eval_res.coverage_status == CoverageStatus(status_value)
    if evidence:
        assert len(eval_res.verified_evidence) == 2
        assert all(
            v.verification_status == EvidenceVerificationStatus.EXACT_MATCH
            for v in eval_res.verified_evidence
        )
        assert eval_res.requires_review is False
    elif status_value == "UNCLEAR":
        assert eval_res.requires_review is True


def test_mapper_flags_unsupported_chunk_id_malformed_json_and_api_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_env(tmp_path)

    # Hallucinated chunk_id is caught by independent verifier and flagged for review
    hallucinated_payload = json.dumps(
        {
            "coverage_status": "FULL_COVERAGE",
            "coverage_explanation": "Claims full coverage.",
            "covered_components": ["Policy"],
            "uncovered_components": [],
            "supporting_evidence": [
                {
                    "policy_id": env["p1_id"],
                    "chunk_id": "hallucinated-chunk-id",
                    "section_reference": "9.9",
                    "relevant_quotation": "Nonexistent verbatim sentence.",
                }
            ],
            "uncertainties": [],
            "conflicting_evidence": [],
            "mapping_notes": [],
        }
    )
    svc1 = _llm_service(monkeypatch, [hallucinated_payload])
    res1 = map_obligation_to_policies(
        env["obl_id"],
        db_path=env["db_path"],
        vector_store=env["store"],
        embedding_provider=env["embedder"],
        llm_service=svc1,
    )
    assert res1.evidence_verification_failures == 1
    assert res1.requires_review is True
    assert res1.verified_evidence[0].verification_status == EvidenceVerificationStatus.UNVERIFIED

    # Malformed JSON from Gemini raises LLMProviderError
    svc2 = _llm_service(monkeypatch, ["{not valid json"])
    with pytest.raises(LLMProviderError):
        map_obligation_to_policies(
            env["obl_id"],
            db_path=env["db_path"],
            vector_store=env["store"],
            embedding_provider=env["embedder"],
            llm_service=svc2,
        )

    # API exception raises LLMProviderError
    svc3 = _llm_service(monkeypatch, [RuntimeError("429 Quota exceeded")])
    with pytest.raises(LLMProviderError):
        map_obligation_to_policies(
            env["obl_id"],
            db_path=env["db_path"],
            vector_store=env["store"],
            embedding_provider=env["embedder"],
            llm_service=svc3,
        )


def test_mapper_zero_evidence_retrieval_returns_unclear_not_false_no_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "zero_ev.db"
    initialize_database(db_path=db_path)
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="Empty Repo Circular",
            authority=Authority.SEBI,
            file_name="sebi.pdf",
            file_path="data/circulars/sebi.pdf",
            file_hash="hash-z1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(document_id=doc.id, clause_number="1", clause_text="Keep audit logs.", page_number=1),
        db_path=db_path,
    )
    obl = obligation_repo.insert_obligations_with_verification(
        [
            (
                ObligationCreate(
                    clause_id=clause.id,
                    obligation_type=ObligationType.MANDATORY,
                    requirement="Keep audit logs for 5 years.",
                    source_quote="Keep audit logs.",
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            )
        ],
        db_path=db_path,
    )[0]

    store = PolicyVectorStore(persist_directory=tmp_path / "chroma", use_native_probe=True)
    # No LLM call should even occur when repository is empty!
    svc = _llm_service(monkeypatch, [AssertionError("LLM should not be called")])

    eval_res = map_obligation_to_policies(
        obl.id,
        db_path=db_path,
        vector_store=store,
        embedding_provider=_embedder(),
        llm_service=svc,
    )
    assert eval_res.retrieval_status == RetrievalStatus.NO_POLICIES_IN_REPOSITORY
    assert eval_res.coverage_status == CoverageStatus.UNCLEAR
    assert eval_res.requires_review is True
