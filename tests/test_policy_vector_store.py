"""Tests for PolicyVectorStore indexing, filtering, persistence, and consistency checks (Stage 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ai.embeddings import EmbeddingProvider
from core.policy_ingest import get_chunks_for_policy, ingest_policy_document
from core.policy_vector_store import PolicyVectorStore
from database.db import initialize_database
from database.schemas import PolicySourceType


def _keyword_embedder() -> EmbeddingProvider:
    class _Model:
        def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
            vecs: list[list[float]] = []
            for text in texts:
                low = text.lower()
                vecs.append(
                    [
                        1.0 if ("security" in low or "ciso" in low or "mfa" in low) else 0.05,
                        1.0 if ("backup" in low or "recovery" in low) else 0.05,
                        1.0 if ("kyc" in low or "customer" in low) else 0.05,
                        0.1,
                    ]
                )
            return vecs

    return EmbeddingProvider(model_name="fake-local-model", model_loader=lambda _: _Model())


class _InMemoryFakeCollection:
    def __init__(self, name: str) -> None:
        self.name = name
        self.records: dict[str, dict[str, Any]] = {}

    def count(self) -> int:
        return len(self.records)

    def get(self, ids: list[str] | None = None, include: list[str] | None = None) -> dict[str, Any]:
        keys = list(self.records.keys()) if ids is None else [k for k in ids if k in self.records]
        return {
            "ids": keys,
            "documents": [self.records[k]["document"] for k in keys],
            "metadatas": [self.records[k]["metadata"] for k in keys],
        }

    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
            self.records[cid] = {"embedding": emb, "document": doc, "metadata": meta}

    def delete(self, ids: list[str] | None = None, where: dict[str, Any] | None = None) -> None:
        if ids is not None:
            for cid in ids:
                self.records.pop(cid, None)
        if where is not None:
            to_del = [
                k
                for k, v in self.records.items()
                if all(v["metadata"].get(fk) == fv for fk, fv in where.items())
            ]
            for cid in to_del:
                self.records.pop(cid, None)

    def query(
        self,
        query_embeddings: list[list[float]],
        n_results: int = 5,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Simple dot-similarity ranking for mock client tests
        q = query_embeddings[0]
        matched: list[tuple[float, str, dict[str, Any]]] = []
        for cid, rec in self.records.items():
            meta = rec["metadata"]
            if where:
                clauses = where.get("$and", [where])
                if not all(meta.get(k) == v for c in clauses for k, v in c.items()):
                    continue
            sim = sum(a * b for a, b in zip(q, rec["embedding"]))
            dist = max(0.0, 1.0 - min(1.0, sim / 2.0))
            matched.append((dist, cid, rec))
        matched.sort(key=lambda x: x[0])
        top = matched[:n_results]
        return {
            "ids": [[m[1] for m in top]],
            "documents": [[m[2]["document"] for m in top]],
            "metadatas": [[m[2]["metadata"] for m in top]],
            "distances": [[m[0] for m in top]],
        }


class _FakeChromaClient:
    def __init__(self) -> None:
        self.cols: dict[str, _InMemoryFakeCollection] = {}

    def get_or_create_collection(self, name: str, metadata: dict[str, Any] | None = None) -> _InMemoryFakeCollection:
        if name not in self.cols:
            self.cols[name] = _InMemoryFakeCollection(name)
        return self.cols[name]


def test_vector_store_index_skip_unchanged_delete_and_metadata_filter(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    policies_dir = tmp_path / "policies"
    initialize_database(db_path=db_path)

    p1 = ingest_policy_document(
        b"1. InfoSec Governance\nCISO oversees security controls and MFA enforcement.",
        file_name="infosec.txt",
        title="InfoSec Policy",
        department="Security",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    p2 = ingest_policy_document(
        b"1. Backup Standard\nNightly database backup and disaster recovery testing.",
        file_name="backup.txt",
        title="Backup Standard",
        source_type=PolicySourceType.STANDARD,
        department="Infrastructure",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert p1.policy_id and p2.policy_id

    from database.repositories import policies as policy_repo

    rec1 = policy_repo.get_policy_by_id(p1.policy_id, db_path=db_path)
    rec2 = policy_repo.get_policy_by_id(p2.policy_id, db_path=db_path)
    assert rec1 and rec2
    chunks1 = get_chunks_for_policy(p1.policy_id, db_path=db_path)
    chunks2 = get_chunks_for_policy(p2.policy_id, db_path=db_path)

    embedder = _keyword_embedder()
    store = PolicyVectorStore(
        persist_directory=tmp_path / "chroma",
        client=_FakeChromaClient(),
    )

    added1 = store.index_policy(rec1, chunks1, embedding_provider=embedder)
    added2 = store.index_policy(rec2, chunks2, embedding_provider=embedder)
    assert added1 == len(chunks1)
    assert added2 == len(chunks2)
    assert store.count() == len(chunks1) + len(chunks2)

    # Re-indexing same chunks with same hash is skipped (no duplicates)
    assert store.index_policy(rec1, chunks1, embedding_provider=embedder) == 0
    assert store.count() == len(chunks1) + len(chunks2)

    q_vec = embedder.embed_query("security MFA controls")
    filtered = store.query_chunks(q_vec, top_k=5, filters={"department": "Infrastructure"})
    assert len(filtered) == len(chunks2)
    assert all(r.department == "Infrastructure" for r in filtered)

    store.delete_policy_chunks(p2.policy_id)
    assert store.count() == len(chunks1)


def test_vector_store_persistence_consistency_and_reindex_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "persist.db"
    policies_dir = tmp_path / "policies"
    chroma_dir = tmp_path / "chroma_persist"
    initialize_database(db_path=db_path)

    p1 = ingest_policy_document(
        b"1. Security Policy\nBoard reviews the security policy annually.",
        file_name="sec_v1.txt",
        title="Security Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert p1.policy_id

    embedder = _keyword_embedder()
    store_a = PolicyVectorStore(persist_directory=chroma_dir, use_native_probe=True)
    report_before = store_a.check_consistency(db_path=db_path)
    assert not report_before.is_consistent
    assert report_before.sqlite_active_chunks == p1.total_chunks
    assert report_before.indexed_chunks == 0

    summary = store_a.reindex_all_active_policies(embedding_provider=embedder, db_path=db_path)
    assert summary["chunks_embedded"] == p1.total_chunks

    report_after = store_a.check_consistency(db_path=db_path)
    assert report_after.is_consistent

    # Reopen a fresh PolicyVectorStore from disk and verify persistence + query ranking
    store_b = PolicyVectorStore(persist_directory=chroma_dir, use_native_probe=True)
    assert store_b.count() == p1.total_chunks
    hits = store_b.query_chunks(embedder.embed_query("Board reviews security policy"), top_k=3)
    assert len(hits) == p1.total_chunks
    assert hits[0].policy_id == p1.policy_id
    assert hits[0].similarity_score > 0.5

    # Supersede with v2 and confirm reindex removes stale v1 chunks cleanly
    p2 = ingest_policy_document(
        b"1. Security Policy Updated\nBoard approves the updated security and MFA policy.",
        file_name="sec_v2.txt",
        title="Security Policy",
        db_path=db_path,
        policies_dir=policies_dir,
    )
    assert p2.policy_id
    stale_report = store_b.check_consistency(db_path=db_path)
    assert not stale_report.is_consistent
    assert len(stale_report.stale_chunk_ids) == p1.total_chunks

    resync = store_b.reindex_all_active_policies(embedding_provider=embedder, db_path=db_path)
    assert resync["stale_chunks_removed"] == p1.total_chunks
    assert resync["chunks_embedded"] == p2.total_chunks
    assert store_b.check_consistency(db_path=db_path).is_consistent
