"""Deterministic obligation deduplication and idempotency checks."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field
from utils.fuzzy_compat import fuzz

from config.settings import get_settings
from database.schemas import DeadlineType, ObligationRecord, ObligationType
from utils.text_utils import normalize_whitespace


class DeduplicationDecision(BaseModel):
    """Deterministic assessment of whether a candidate obligation duplicates an existing one."""

    idempotency_key: str
    is_exact_idempotent: bool = False
    duplicate_flag: bool = False
    duplicate_of: str | None = None
    similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    reason: str | None = None


def _norm_optional(value: str | None) -> str:
    if not value:
        return ""
    return normalize_whitespace(value).lower()


def compute_idempotency_key(
    *,
    document_id: str,
    clause_id: str,
    source_quote: str,
    requirement: str,
    extraction_version: str,
) -> str:
    """Compute a stable SHA-256 identity incorporating document, clause, quote, requirement, and version."""
    payload = {
        "document_id": document_id,
        "clause_id": clause_id,
        "source_quote": _norm_optional(source_quote),
        "requirement": _norm_optional(requirement),
        "extraction_version": extraction_version.strip(),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _entities_compatible(entity_a: str | None, entity_b: str | None) -> bool:
    norm_a = _norm_optional(entity_a)
    norm_b = _norm_optional(entity_b)
    if not norm_a or not norm_b:
        return True
    return norm_a == norm_b or fuzz.token_sort_ratio(norm_a, norm_b) >= 85.0


def _meaningful_context_differs(
    *,
    cand_deadline_text: str | None,
    cand_deadline_date: str | None,
    cand_deadline_type: DeadlineType,
    cand_conditions: str | None,
    existing: ObligationRecord,
) -> bool:
    if (cand_deadline_date or existing.deadline_date) and (
        cand_deadline_date != existing.deadline_date
    ):
        return True
    if (
        cand_deadline_type != DeadlineType.NOT_SPECIFIED
        and existing.deadline_type != DeadlineType.NOT_SPECIFIED
        and cand_deadline_type != existing.deadline_type
    ):
        return True
    norm_cand_dl = _norm_optional(cand_deadline_text)
    norm_ex_dl = _norm_optional(existing.deadline_text)
    if norm_cand_dl and norm_ex_dl and fuzz.token_sort_ratio(norm_cand_dl, norm_ex_dl) < 85.0:
        return True
    norm_cand_cond = _norm_optional(cand_conditions)
    norm_ex_cond = _norm_optional(existing.applicability_conditions)
    if norm_cand_cond and norm_ex_cond and fuzz.token_sort_ratio(norm_cand_cond, norm_ex_cond) < 85.0:
        return True
    return False


def check_duplicate_obligation(
    *,
    document_id: str,
    clause_id: str,
    requirement: str,
    source_quote: str,
    obligation_type: ObligationType,
    applicable_entity: str | None = None,
    applicability_conditions: str | None = None,
    deadline_text: str | None = None,
    deadline_date: str | None = None,
    deadline_type: DeadlineType = DeadlineType.NOT_SPECIFIED,
    extraction_version: str = "stage5_v1",
    existing_obligations: list[ObligationRecord] = (),  # type: ignore[assignment]
    similarity_threshold: float | None = None,
) -> DeduplicationDecision:
    """Check whether a candidate obligation is an idempotent repeat or a potential duplicate."""
    idem_key = compute_idempotency_key(
        document_id=document_id,
        clause_id=clause_id,
        source_quote=source_quote,
        requirement=requirement,
        extraction_version=extraction_version,
    )
    threshold = (
        similarity_threshold
        if similarity_threshold is not None
        else get_settings().duplicate_similarity_threshold
    )

    norm_req = _norm_optional(requirement)
    norm_quote = _norm_optional(source_quote)

    for existing in existing_obligations:
        if existing.idempotency_key == idem_key:
            return DeduplicationDecision(
                idempotency_key=idem_key,
                is_exact_idempotent=True,
                duplicate_flag=False,
                duplicate_of=existing.id,
                similarity_score=100.0,
                reason="Exact idempotent match for same clause, quotation, requirement, and version.",
            )
        if (
            existing.clause_id == clause_id
            and _norm_optional(existing.source_quote) == norm_quote
            and _norm_optional(existing.requirement) == norm_req
        ):
            return DeduplicationDecision(
                idempotency_key=idem_key,
                is_exact_idempotent=True,
                duplicate_flag=False,
                duplicate_of=existing.id,
                similarity_score=100.0,
                reason="Identical requirement and source quotation already extracted for this clause.",
            )

    best_match: ObligationRecord | None = None
    best_score = 0.0

    for existing in existing_obligations:
        if existing.obligation_type != obligation_type:
            continue
        if not _entities_compatible(applicable_entity, existing.applicable_entity):
            continue
        if _meaningful_context_differs(
            cand_deadline_text=deadline_text,
            cand_deadline_date=deadline_date,
            cand_deadline_type=deadline_type,
            cand_conditions=applicability_conditions,
            existing=existing,
        ):
            continue

        score = float(fuzz.token_sort_ratio(norm_req, _norm_optional(existing.requirement)))
        if score >= threshold and score > best_score:
            best_score = score
            best_match = existing

    if best_match is not None:
        return DeduplicationDecision(
            idempotency_key=idem_key,
            is_exact_idempotent=False,
            duplicate_flag=True,
            duplicate_of=best_match.id,
            similarity_score=round(best_score, 2),
            reason=(
                f"Potential duplicate of obligation {best_match.id[:8]} "
                f"(similarity={best_score:.1f}%, same type and compatible entity)."
            ),
        )

    return DeduplicationDecision(idempotency_key=idem_key)
