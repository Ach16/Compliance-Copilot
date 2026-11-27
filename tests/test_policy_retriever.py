"""Tests for semantic policy and control retrieval (Stage 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ai.embeddings import EmbeddingProvider
from core.policy_ingest import ingest_policy_document
from core.policy_retriever import RetrievalStatus, retrieve_policy_evidence
from core.policy_vector_store import PolicyVectorStore
from database.db import initialize_database
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obligation_repo
from database.schemas import (
    Authority,
    CitationStatus,
    ClauseCreate,
    DocumentCreate,
    ObligationCreate,
    ObligationType,
    PolicySourceType,
)
from utils.exceptions import ValidationError


def _semantic_embedder() -> EmbeddingProvider:
    class _Model:
        def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
            out: list[list[float]] = []
            for text in texts:
                low = text.lower()
                # Orthogonal-ish unit-friendly feature dimensions
                sec = 1.0 if any(k in low for k in ("board", "information security", "ciso")) else 0.0
                kyc = 1.0 if any(k in low for k in ("kyc", "customer due diligence")) else 0.0
                bcp = 1.0 if any(k in low for k in ("backup", "disaster recovery")) else 0.0
                out.append([sec, kyc, bcp, 0.05])
            return out

    return EmbeddingProvider(model_name="fake-bge", model_loader=lambda _: _Model())


def _seed_obligation(db_path: Path, requirement: str = "Establish board-approved information security policy annually.") -> str:
    doc = doc_repo.insert_document(
        DocumentCreate(
            title="RBI InfoSec Circular",
            authority=Authority.RBI,
            file_name="rbi.pdf",
            file_path="data/circulars/rbi.pdf",
            file_hash="hash-ret-1",
        ),
        db_path=db_path,
    )
    clause = clause_repo.insert_clause(
        ClauseCreate(
            document_id=doc.id,
            clause_number="4.1",
            clause_text=requirement,
            page_number=1,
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
                    regulatory_action="Establish and annually review information security policy",
                    applicable_entity="Regulated Entity",
                    source_quote=requirement,
                ),
                CitationStatus.EXACT_MATCH,
                1.0,
                1,
            )
        ],
        db_path=db_path,
    )[0]
    return obl.id


def test_retriever_handles_empty_repository_and_unindexed_store(tmp_path: Path) -> None:
    db_path = tmp_path / "empty_ret.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)
    obl_id = _seed_obligation(db_path)

    embedder = _semantic_embedder()
    store = PolicyVectorStore(persist_directory=tmp_path / "chroma", use_native_probe=True)

    empty_res = retrieve_policy_evidence(
        obl_id, db_path=db_path, vector_store=store, embedding_provider=embedder
    )
    assert empty_res.status == RetrievalStatus.NO_POLICIES_IN_REPOSITORY
    assert empty_res.results == []

    # Add a policy to SQLite without indexing vectors yet
    ingest_policy_document(
        b"1. InfoSec\nBoard-approved information security policy.",
        file_name="infosec.txt",
        title="InfoSec Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    unindexed_res = retrieve_policy_evidence(
        obl_id, db_path=db_path, vector_store=store, embedding_provider=embedder
    )
    assert unindexed_res.status == RetrievalStatus.NO_ACTIVE_CHUNKS_INDEXED


def test_retriever_ranks_relevant_policies_above_irrelevant_and_filters_active_versions(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "ret.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)
    obl_id = _seed_obligation(db_path)

    p_sec_v1 = ingest_policy_document(
        b"1. Legacy InfoSec\nLegacy CISO security policy text.",
        file_name="infosec_v1.txt",
        title="Information Security Policy",
        department="Security",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    p_sec_v2 = ingest_policy_document(
        b"1. Board Information Security Governance\n"
        b"The Board reviews and approves the Information Security Policy annually with the CISO.",
        file_name="infosec_v2.txt",
        title="Information Security Policy",
        department="Security",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    ingest_policy_document(
        b"1. Backup Retention\nDaily tape backup and disaster recovery drills.",
        file_name="backup.txt",
        title="Backup Policy",
        source_type=PolicySourceType.STANDARD,
        department="Infrastructure",
        db_path=db_path,
        policies_dir=policies_dir,
    )

    embedder = _semantic_embedder()
    store = PolicyVectorStore(persist_directory=tmp_path / "chroma", use_native_probe=True)
    store.reindex_all_active_policies(embedding_provider=embedder, db_path=db_path)

    res = retrieve_policy_evidence(
        obl_id,
        top_k=5,
        min_similarity=0.3,
        db_path=db_path,
        vector_store=store,
        embedding_provider=embedder,
    )
    assert res.status == RetrievalStatus.RETRIEVED
    assert len(res.results) == 1
    assert res.results[0].policy_id == p_sec_v2.policy_id
    assert res.results[0].policy_id != p_sec_v1.policy_id

    # Metadata filter returning no relevant chunks produces NO_RELEVANT_EVIDENCE
    filtered_none = retrieve_policy_evidence(
        obl_id,
        top_k=5,
        min_similarity=0.95,
        filters={"department": "Infrastructure"},
        db_path=db_path,
        vector_store=store,
        embedding_provider=embedder,
    )
    assert filtered_none.status == RetrievalStatus.NO_RELEVANT_EVIDENCE
    assert filtered_none.results == []


def test_retriever_raises_on_missing_obligation(tmp_path: Path) -> None:
    db_path = tmp_path / "missing_obl.db"
    initialize_database(db_path=db_path)
    with pytest.raises(ValidationError, match="Obligation not found"):
        retrieve_policy_evidence("does-not-exist", db_path=db_path)
