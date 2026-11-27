"""Employee Policy Q&A Assistant grounded in indexed internal policies and controls."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ai.embeddings import get_embedding_provider
from core.compliance_references import find_matching_controls
from core.llm import get_llm_service
from core.policy_vector_store import PolicyVectorStore
from database.db import get_connection, initialize_database
from database.repositories import policies as policy_repo
from utils.exceptions import CopilotError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.policy_qa")


class PolicyQACitation(BaseModel):
    policy_id: str
    policy_title: str
    section_reference: str | None = None
    page_number: int | None = None
    similarity_score: float
    excerpt: str


class PolicyQAControlHit(BaseModel):
    control_id: str
    control_name: str
    owner: str = ""
    department: str = ""
    status: str = ""


class PolicyQAResponse(BaseModel):
    question: str
    answer: str
    mode: str = "ai_grounded"
    confidence_score: int
    citations: list[PolicyQACitation] = Field(default_factory=list)
    related_controls: list[PolicyQAControlHit] = Field(default_factory=list)
    note: str | None = None


_SYSTEM_PROMPT = (
    "You are VigilantAI's Employee Policy Q&A Assistant. Answer the employee's question "
    "strictly and concisely using ONLY the provided internal policy excerpts and internal controls. "
    "Cite specific policies, sections, and page numbers in brackets like [Policy Title, Section X, p. Y]. "
    "If the provided excerpts do not cover part of the question, state clearly what is not covered "
    "and recommend contacting Compliance. Do not invent policy rules."
)


def _compute_qa_confidence(similarities: list[float], *, has_controls: bool) -> int:
    if not similarities:
        return 35 if has_controls else 20
    top = similarities[0]
    base = round(top * 115)
    if len(similarities) >= 2 and similarities[1] >= 0.55:
        base += 3
    if has_controls:
        base += 2
    return max(25, min(98, base))


def _build_extractive_fallback(
    question: str,
    citations: list[PolicyQACitation],
    controls: list[PolicyQAControlHit],
) -> str:
    if not citations and not controls:
        return (
            "No matching internal policy sections were found for your question. "
            "Please rephrase your question or contact the Compliance team for guidance."
        )

    lines: list[str] = []
    if citations:
        top = citations[0]
        loc = ", ".join(
            part
            for part in [
                top.policy_title,
                f"Section {top.section_reference}" if top.section_reference else None,
                f"p. {top.page_number}" if top.page_number else None,
            ]
            if part
        )
        lines.append(f"Based on **{loc}**, the most relevant policy guidance states:")
        lines.append(f"> {top.excerpt}")
        if len(citations) > 1:
            others = ", ".join(
                f"{c.policy_title}" + (f" (p. {c.page_number})" if c.page_number else "")
                for c in citations[1:3]
            )
            lines.append(f"Additional relevant sections were found in: {others}.")
    if controls:
        ctrl_names = "; ".join(f"{c.control_id}: {c.control_name}" for c in controls[:3])
        lines.append(f"Related internal controls: {ctrl_names}.")
    return "\n\n".join(lines)


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "our", "that", "the", "to", "what",
    "when", "where", "which", "who", "with",
}


def _tokenize_qa(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) > 1 and tok not in _STOPWORDS
    }


def _lexical_policy_search(
    question: str,
    *,
    top_k: int,
    policy_id: str | None,
    policy_titles: dict[str, str],
    db_path: Path | None,
) -> list[PolicyQACitation]:
    """Low-memory SQLite lexical retrieval used on constrained hosts (e.g. Render 512MB)."""
    q_tokens = _tokenize_qa(question)
    if not q_tokens:
        return []

    sql = (
        "SELECT pc.policy_id, pc.section_number, pc.section_title, pc.page_number, pc.chunk_text "
        "FROM policy_chunks pc "
        "JOIN policies p ON p.id = pc.policy_id "
        "WHERE p.is_active_version = 1"
    )
    params: list[Any] = []
    if policy_id:
        sql += " AND pc.policy_id = ?"
        params.append(policy_id)

    with get_connection(db_path=db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    scored: list[tuple[float, Any]] = []
    for row in rows:
        pid, sec_num, sec_title, page_num, chunk_text = row
        title = policy_titles.get(pid, pid)
        haystack = f"{title} {sec_num or ''} {sec_title or ''} {chunk_text or ''}"
        c_tokens = _tokenize_qa(haystack)
        if not c_tokens:
            continue
        overlap = len(q_tokens & c_tokens)
        if overlap == 0:
            continue
        recall = overlap / len(q_tokens)
        # Map lexical overlap into a calibrated [0.35, 0.90] similarity range
        sim = min(0.90, 0.35 + 0.55 * recall)
        scored.append((sim, row))

    scored.sort(key=lambda item: item[0], reverse=True)
    out: list[PolicyQACitation] = []
    for sim, row in scored[: max(1, min(top_k, 10))]:
        pid, sec_num, sec_title, page_num, chunk_text = row
        excerpt = (chunk_text or "").strip()
        if len(excerpt) > 600:
            excerpt = excerpt[:597].rstrip() + "..."
        sec_parts = [p for p in (sec_num, sec_title) if p]
        out.append(
            PolicyQACitation(
                policy_id=pid,
                policy_title=policy_titles.get(pid, pid),
                section_reference=" — ".join(sec_parts) if sec_parts else None,
                page_number=page_num,
                similarity_score=round(float(sim), 4),
                excerpt=excerpt,
            )
        )
    return out


def answer_policy_question(
    question: str,
    *,
    top_k: int = 5,
    policy_id: str | None = None,
    db_path: Path | None = None,
) -> PolicyQAResponse:
    """Answer an employee compliance/policy question using vector retrieval + optional LLM synthesis."""
    q = (question or "").strip()
    if not q:
        raise ValidationError("Please enter a policy question.")

    initialize_database(db_path=db_path)
    policies = policy_repo.get_all_policies(active_only=True, db_path=db_path)
    policy_titles = {p.id: (p.title or p.source or "Internal Policy") for p in policies}

    citations: list[PolicyQACitation] = []
    low_mem = bool(os.getenv("RENDER") or os.getenv("LOW_MEMORY_MODE"))
    if policies and not low_mem:
        try:
            store = PolicyVectorStore()
            if store.count() > 0:
                provider = get_embedding_provider()
                query_vec = provider.embed_query(q)
                filters: dict[str, Any] | None = {"policy_id": policy_id} if policy_id else None
                hits = store.query_chunks(
                    query_vec,
                    top_k=max(1, min(top_k, 10)),
                    filters=filters,
                    active_only=True,
                )
                for hit in hits:
                    if hit.similarity_score < 0.20:
                        continue
                    excerpt = hit.chunk_text.strip()
                    if len(excerpt) > 600:
                        excerpt = excerpt[:597].rstrip() + "..."
                    sec_parts = [p for p in (hit.section_number, hit.section_title) if p]
                    sec_ref = " — ".join(sec_parts) if sec_parts else None
                    citations.append(
                        PolicyQACitation(
                            policy_id=hit.policy_id,
                            policy_title=hit.policy_title or policy_titles.get(hit.policy_id, hit.policy_id),
                            section_reference=sec_ref,
                            page_number=hit.page_number,
                            similarity_score=round(float(hit.similarity_score), 4),
                            excerpt=excerpt,
                        )
                    )
        except Exception as exc:
            logger.warning("Vector retrieval unavailable (%s); using SQLite lexical fallback.", exc)

    if policies and not citations:
        citations = _lexical_policy_search(
            q,
            top_k=top_k,
            policy_id=policy_id,
            policy_titles=policy_titles,
            db_path=db_path,
        )

    raw_controls = find_matching_controls(q, limit=4)
    related_controls = [
        PolicyQAControlHit(
            control_id=str(getattr(c, "control_id", "") or ""),
            control_name=str(getattr(c, "description", "") or ""),
            owner=str(getattr(c, "owner_role", "") or ""),
            department=str(getattr(c, "linked_policy", "") or ""),
            status=str(getattr(c, "status", "") or ""),
        )
        for c in raw_controls
    ]

    confidence = _compute_qa_confidence(
        [c.similarity_score for c in citations],
        has_controls=bool(related_controls),
    )

    if not citations and not related_controls:
        return PolicyQAResponse(
            question=q,
            answer=(
                "No relevant internal policy clauses or controls matched your question. "
                "Try different keywords or contact Compliance for guidance."
            ),
            mode="extractive_fallback",
            confidence_score=confidence,
            citations=[],
            related_controls=[],
        )

    context_blocks: list[str] = []
    for idx, c in enumerate(citations, start=1):
        sec = f", Section {c.section_reference}" if c.section_reference else ""
        pg = f", p. {c.page_number}" if c.page_number else ""
        context_blocks.append(f"[{idx}] {c.policy_title}{sec}{pg} (similarity={c.similarity_score:.2f}):\n{c.excerpt}")
    if related_controls:
        ctrl_lines = "\n".join(
            f"- {c.control_id} | {c.control_name} | Owner: {c.owner} ({c.department}) | Status: {c.status}"
            for c in related_controls
        )
        context_blocks.append(f"Internal Controls:\n{ctrl_lines}")

    prompt = f"Employee Question: {q}\n\nRelevant Internal Policy Excerpts:\n\n" + "\n\n".join(context_blocks)

    try:
        llm = get_llm_service()
        res = llm.generate(
            prompt,
            system_prompt=_SYSTEM_PROMPT,
            use_system_base=False,
            temperature=0.1,
            use_cache=True,
        )
        answer_text = (res.content or "").strip() if res.success else ""
        if answer_text:
            return PolicyQAResponse(
                question=q,
                answer=answer_text,
                mode="ai_grounded",
                confidence_score=confidence,
                citations=citations,
                related_controls=related_controls,
            )
        if res.error:
            logger.warning("Policy Q&A LLM synthesis returned error (%s); using extractive fallback.", res.error)
    except CopilotError as exc:
        logger.warning("Policy Q&A LLM synthesis unavailable (%s); returning extractive fallback.", exc)

    return PolicyQAResponse(
        question=q,
        answer=_build_extractive_fallback(q, citations, related_controls),
        mode="extractive_fallback",
        confidence_score=confidence,
        citations=citations,
        related_controls=related_controls,
        note="Returned direct policy excerpts because the LLM service is currently unavailable or rate-limited.",
    )
