"""ChromaDB policy and control vector store with consistency checking and reindexing (Stage 6)."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.embeddings import EmbeddingProvider, get_embedding_provider
from config.settings import get_settings
from database.repositories import policies as policy_repo
from database.schemas import PolicyChunkRecord, PolicyRecord
from utils.exceptions import VectorStoreError
from utils.logger import get_logger

logger = get_logger("core.policy_vector_store")

_PROBE_LOCK = threading.Lock()
_CHROMA_NATIVE_SAFE: bool | None = None


class IndexedChunkRecord(BaseModel):
    """Ranked policy/control chunk returned from semantic vector retrieval."""

    chunk_id: str
    policy_id: str
    policy_title: str
    policy_version: int = 1
    source_type: str
    section_number: str | None = None
    section_title: str | None = None
    page_number: int | None = None
    department: str | None = None
    owner_role: str | None = None
    effective_date: str | None = None
    is_active_version: bool = True
    chunk_hash: str | None = None
    chunk_text: str
    similarity_score: float = Field(ge=0.0, le=1.0)


class IndexConsistencyReport(BaseModel):
    """Comparison between SQLite authoritative policy chunks and the vector index."""

    sqlite_active_chunks: int = 0
    indexed_chunks: int = 0
    missing_chunk_ids: list[str] = Field(default_factory=list)
    stale_chunk_ids: list[str] = Field(default_factory=list)
    outdated_hash_chunk_ids: list[str] = Field(default_factory=list)
    is_consistent: bool = True
    backend: str = "chromadb"


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    score = dot / (norm_a * norm_b)
    return round(min(max(score, 0.0), 1.0), 6)


def _matches_where(metadata: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    if "$and" in where:
        return all(_matches_where(metadata, sub) for sub in where["$and"])
    for key, expected in where.items():
        if isinstance(expected, dict):
            if "$in" in expected:
                if metadata.get(key) not in expected["$in"]:
                    return False
            elif "$ne" in expected:
                if metadata.get(key) == expected["$ne"]:
                    return False
        elif metadata.get(key) != expected:
            return False
    return True


class _LocalPersistentFallbackCollection:
    """Persistent JSON-backed vector collection implementing ChromaDB's collection subset.

    Activated only when ChromaDB's native Rust extension fails a subprocess safety probe on
    environments missing required native runtime libraries. SQLite remains authoritative.
    """

    def __init__(self, persist_dir: Path, collection_name: str) -> None:
        self._file_path = persist_dir / f"{collection_name}_fallback.json"
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self._file_path.is_file():
            try:
                data = json.loads(self._file_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._records = data
            except Exception as exc:
                logger.warning("Failed to load vector index file %s: %s", self._file_path, exc)
                self._records = {}

    def _save(self) -> None:
        self._file_path.parent.mkdir(parents=True, exist_ok=True)
        self._file_path.write_text(
            json.dumps(self._records, ensure_ascii=True),
            encoding="utf-8",
        )

    def count(self) -> int:
        with self._lock:
            return len(self._records)

    def get(
        self,
        *,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
        include: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            matched_ids: list[str] = []
            matched_docs: list[str] = []
            matched_metas: list[dict[str, Any]] = []
            for cid, rec in self._records.items():
                if ids is not None and cid not in ids:
                    continue
                if not _matches_where(rec["metadata"], where):
                    continue
                matched_ids.append(cid)
                matched_docs.append(rec["document"])
                matched_metas.append(rec["metadata"])
            return {
                "ids": matched_ids,
                "documents": matched_docs,
                "metadatas": matched_metas,
            }

    def upsert(
        self,
        *,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        with self._lock:
            for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
                self._records[cid] = {
                    "embedding": [float(x) for x in emb],
                    "document": doc,
                    "metadata": dict(meta),
                }
            self._save()

    def delete(
        self,
        *,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            to_remove: list[str] = []
            for cid, rec in self._records.items():
                if ids is not None and cid in ids:
                    to_remove.append(cid)
                elif where is not None and _matches_where(rec["metadata"], where):
                    to_remove.append(cid)
            for cid in to_remove:
                self._records.pop(cid, None)
            if to_remove:
                self._save()

    def query(
        self,
        *,
        query_embeddings: list[list[float]],
        n_results: int = 5,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        q_vec = query_embeddings[0]
        scored: list[tuple[float, str, dict[str, Any]]] = []
        with self._lock:
            for cid, rec in self._records.items():
                if not _matches_where(rec["metadata"], where):
                    continue
                sim = _cosine_similarity(q_vec, rec["embedding"])
                distance = max(0.0, 1.0 - sim)
                scored.append((distance, cid, rec))

        scored.sort(key=lambda item: item[0])
        top = scored[: max(0, n_results)]
        return {
            "ids": [[item[1] for item in top]],
            "distances": [[item[0] for item in top]],
            "documents": [[item[2]["document"] for item in top]],
            "metadatas": [[item[2]["metadata"] for item in top]],
        }


def _probe_chromadb_native(persist_dir: Path) -> bool:
    """Safely check in an isolated subprocess whether ChromaDB native upsert succeeds."""
    global _CHROMA_NATIVE_SAFE
    with _PROBE_LOCK:
        if _CHROMA_NATIVE_SAFE is not None:
            return _CHROMA_NATIVE_SAFE
        probe_dir = persist_dir / "_probe"
        probe_dir.mkdir(parents=True, exist_ok=True)
        code = (
            "import shutil, chromadb; from chromadb.config import Settings; "
            f"p = {str(probe_dir)!r}; "
            "c = chromadb.PersistentClient(path=p, settings=Settings(anonymized_telemetry=False)); "
            "col = c.get_or_create_collection(name='probe_col', metadata={'hnsw:space': 'cosine'}); "
            "col.upsert(ids=['p1'], embeddings=[[0.1, 0.2, 0.3]], documents=['ok'], metadatas=[{'k': 'v'}]); "
            "res = col.query(query_embeddings=[[0.1, 0.2, 0.3]], n_results=1); "
            "assert res['ids'] == [['p1']]; "
            "c.delete_collection('probe_col')"
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                timeout=15,
                check=False,
            )
            _CHROMA_NATIVE_SAFE = proc.returncode == 0
        except Exception:
            _CHROMA_NATIVE_SAFE = False
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)

        if not _CHROMA_NATIVE_SAFE:
            logger.warning(
                "ChromaDB native Rust upsert probe failed on this host; "
                "using persistent local vector fallback under %s.",
                persist_dir,
            )
        return _CHROMA_NATIVE_SAFE


class PolicyVectorStore:
    """Persistent vector index for policy and control chunks backed by ChromaDB."""

    def __init__(
        self,
        *,
        persist_directory: Path | None = None,
        collection_name: str | None = None,
        client: Any = None,
        use_native_probe: bool = True,
    ) -> None:
        settings = get_settings()
        self._persist_dir = (persist_directory or settings.chroma_persist_directory).resolve()
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = (collection_name or settings.policy_collection_name).strip()
        self._backend = "chromadb"

        if client is not None:
            self._client = client
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return

        if not use_native_probe or _probe_chromadb_native(self._persist_dir):
            try:
                import chromadb
                from chromadb.config import Settings as ChromaSettings

                self._client = chromadb.PersistentClient(
                    path=str(self._persist_dir),
                    settings=ChromaSettings(anonymized_telemetry=False),
                )
                self._collection = self._client.get_or_create_collection(
                    name=self._collection_name,
                    metadata={"hnsw:space": "cosine"},
                )
                return
            except Exception as exc:
                logger.warning("Falling back from ChromaDB initialization (%s): %s", self._persist_dir, exc)

        self._backend = "local_persistent_fallback"
        self._client = None
        self._collection = _LocalPersistentFallbackCollection(
            self._persist_dir, self._collection_name
        )

    @property
    def backend_name(self) -> str:
        return self._backend

    @property
    def collection_name(self) -> str:
        return self._collection_name

    @property
    def persist_directory(self) -> Path:
        return self._persist_dir

    def count(self) -> int:
        """Return total number of indexed chunks in the vector collection."""
        return int(self._collection.count())

    @staticmethod
    def _build_metadata(policy: PolicyRecord, chunk: PolicyChunkRecord) -> dict[str, Any]:
        return {
            "policy_id": policy.id,
            "policy_title": policy.title or policy.source,
            "policy_version": int(policy.version_number),
            "source_type": policy.source_type.value,
            "section_number": chunk.section_number or policy.section or "",
            "section_title": chunk.section_title or "",
            "page_number": int(chunk.page_number) if chunk.page_number is not None else 0,
            "department": policy.department or "",
            "owner_role": policy.owner_role or "",
            "effective_date": policy.effective_date or "",
            "is_active_version": bool(policy.is_active_version),
            "chunk_hash": chunk.chunk_hash,
        }

    def get_existing_hashes(self, chunk_ids: list[str]) -> dict[str, str]:
        """Return `{chunk_id: chunk_hash}` for chunks already present in the index."""
        if not chunk_ids:
            return {}
        existing = self._collection.get(ids=chunk_ids, include=["metadatas"])
        result: dict[str, str] = {}
        ids_list = existing.get("ids") or []
        metas_list = existing.get("metadatas") or []
        for cid, meta in zip(ids_list, metas_list):
            if meta and isinstance(meta, dict) and meta.get("chunk_hash"):
                result[str(cid)] = str(meta["chunk_hash"])
        return result

    def upsert_policy_chunks(
        self,
        policy: PolicyRecord,
        chunks: list[PolicyChunkRecord],
        embeddings: list[list[float]],
    ) -> int:
        """Upsert policy chunks with explicit embedding vectors and metadata."""
        if not chunks:
            return 0
        if len(chunks) != len(embeddings):
            raise VectorStoreError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)})."
            )

        ids = [c.id for c in chunks]
        documents = [c.chunk_text for c in chunks]
        metadatas = [self._build_metadata(policy, c) for c in chunks]
        self._collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )
        return len(chunks)

    def index_policy(
        self,
        policy: PolicyRecord,
        chunks: list[PolicyChunkRecord],
        embedding_provider: EmbeddingProvider | None = None,
        *,
        force: bool = False,
    ) -> int:
        """Embed and upsert only new or modified chunks for a policy record."""
        if not chunks:
            return 0

        provider = embedding_provider or get_embedding_provider()
        existing_hashes = {} if force else self.get_existing_hashes([c.id for c in chunks])

        pending_chunks = [
            c for c in chunks if force or existing_hashes.get(c.id) != c.chunk_hash
        ]
        if not pending_chunks:
            logger.debug("All %d chunks for policy %s already indexed with matching hashes.", len(chunks), policy.id)
            return 0

        vectors = provider.embed_documents([c.chunk_text for c in pending_chunks])
        return self.upsert_policy_chunks(policy, pending_chunks, vectors)

    def delete_policy_chunks(self, policy_id: str) -> None:
        """Remove all indexed chunks belonging to a policy ID."""
        self._collection.delete(where={"policy_id": policy_id})

    @staticmethod
    def _build_where_filter(
        filters: dict[str, Any] | None,
        *,
        active_only: bool,
    ) -> dict[str, Any] | None:
        clauses: list[dict[str, Any]] = []
        if active_only:
            clauses.append({"is_active_version": True})
        if filters:
            for key, val in filters.items():
                if val is not None and val != "":
                    clauses.append({key: val})
        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    def query_chunks(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
        active_only: bool = True,
    ) -> list[IndexedChunkRecord]:
        """Search indexed chunks by embedding vector and optional metadata filters."""
        total = self.count()
        if total == 0:
            return []

        where_clause = self._build_where_filter(filters, active_only=active_only)
        n_results = min(max(1, top_k), total)

        try:
            raw = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=where_clause,
            )
        except Exception as exc:
            logger.exception("Vector store query failed: %s", exc)
            raise VectorStoreError(f"Policy vector search failed: {exc}") from exc

        ids_batch = (raw.get("ids") or [[]])[0]
        docs_batch = (raw.get("documents") or [[]])[0]
        metas_batch = (raw.get("metadatas") or [[]])[0]
        dists_batch = (raw.get("distances") or [[]])[0]

        results: list[IndexedChunkRecord] = []
        for idx, chunk_id in enumerate(ids_batch):
            meta = metas_batch[idx] if idx < len(metas_batch) and metas_batch[idx] else {}
            doc_text = docs_batch[idx] if idx < len(docs_batch) else ""
            dist = float(dists_batch[idx]) if idx < len(dists_batch) else 1.0
            sim = round(min(max(1.0 - dist, 0.0), 1.0), 4)
            raw_page = meta.get("page_number")
            page_num = int(raw_page) if isinstance(raw_page, int) and raw_page > 0 else None

            results.append(
                IndexedChunkRecord(
                    chunk_id=str(chunk_id),
                    policy_id=str(meta.get("policy_id", "")),
                    policy_title=str(meta.get("policy_title", "")),
                    policy_version=int(meta.get("policy_version", 1)),
                    source_type=str(meta.get("source_type", "Policy")),
                    section_number=str(meta.get("section_number") or "") or None,
                    section_title=str(meta.get("section_title") or "") or None,
                    page_number=page_num,
                    department=str(meta.get("department") or "") or None,
                    owner_role=str(meta.get("owner_role") or "") or None,
                    effective_date=str(meta.get("effective_date") or "") or None,
                    is_active_version=bool(meta.get("is_active_version", True)),
                    chunk_hash=str(meta.get("chunk_hash") or "") or None,
                    chunk_text=str(doc_text),
                    similarity_score=sim,
                )
            )
        return results

    def check_consistency(self, db_path: Path | None = None) -> IndexConsistencyReport:
        """Compare active SQLite policy chunks against indexed vector chunks."""
        active_pairs = policy_repo.get_all_active_policy_chunks(db_path=db_path)
        sqlite_map = {chunk.id: chunk.chunk_hash for chunk, _ in active_pairs}

        indexed = self._collection.get(include=["metadatas"])
        indexed_ids = indexed.get("ids") or []
        indexed_metas = indexed.get("metadatas") or []
        indexed_map = {
            str(cid): str((meta or {}).get("chunk_hash", ""))
            for cid, meta in zip(indexed_ids, indexed_metas)
        }

        missing = [cid for cid in sqlite_map if cid not in indexed_map]
        stale = [cid for cid in indexed_map if cid not in sqlite_map]
        outdated = [
            cid
            for cid, chash in sqlite_map.items()
            if cid in indexed_map and indexed_map[cid] != chash
        ]

        return IndexConsistencyReport(
            sqlite_active_chunks=len(sqlite_map),
            indexed_chunks=len(indexed_map),
            missing_chunk_ids=missing,
            stale_chunk_ids=stale,
            outdated_hash_chunk_ids=outdated,
            is_consistent=(not missing and not stale and not outdated),
            backend=self._backend,
        )

    def reindex_all_active_policies(
        self,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        db_path: Path | None = None,
        force: bool = False,
    ) -> dict[str, int]:
        """Rebuild or reconcile vector embeddings from authoritative SQLite policy chunks."""
        provider = embedding_provider or get_embedding_provider()
        active_pairs = policy_repo.get_all_active_policy_chunks(db_path=db_path)
        report = self.check_consistency(db_path=db_path)

        if report.stale_chunk_ids:
            self._collection.delete(ids=report.stale_chunk_ids)

        grouped: dict[str, tuple[PolicyRecord, list[PolicyChunkRecord]]] = {}
        for chunk, policy in active_pairs:
            if policy.id not in grouped:
                grouped[policy.id] = (policy, [])
            grouped[policy.id][1].append(chunk)

        indexed_count = 0
        for policy, chunks in grouped.values():
            indexed_count += self.index_policy(
                policy,
                chunks,
                embedding_provider=provider,
                force=force,
            )

        return {
            "active_policies": len(grouped),
            "active_chunks": len(active_pairs),
            "chunks_embedded": indexed_count,
            "stale_chunks_removed": len(report.stale_chunk_ids),
        }
