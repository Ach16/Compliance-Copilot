"""Independent Python regulatory citation verification and page-resolution engine."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from pydantic import BaseModel, Field
from utils.fuzzy_compat import fuzz

from config.settings import get_settings
from core.extract import extract_pdf_pages
from database.schemas import CitationStatus, ClausePageRecord, ClauseRecord
from utils.exceptions import DocumentProcessingError
from utils.logger import get_logger

logger = get_logger("core.citation_verifier")

HIGH_CONFIDENCE_FUZZY_SCORE = 98.0
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff]")
_HYPHEN_WRAP_RE = re.compile(r"([A-Za-z])-\s*\r?\n\s*([a-z])")


class CitationVerificationResult(BaseModel):
    """Independent verification outcome for an extracted verbatim quotation."""

    citation_status: CitationStatus
    similarity_score: float | None = Field(default=None, ge=0.0, le=1.0)
    rapidfuzz_score: float | None = Field(default=None, ge=0.0, le=100.0)
    high_confidence_probable: bool = False
    source_page_number: int | None = Field(default=None, ge=1)
    matched_excerpt: str | None = None
    verification_notes: str


def normalize_for_exact_comparison(text: str) -> str:
    """Normalize line endings, NBSP, and repeated whitespace while preserving all tokens."""
    cleaned = _ZERO_WIDTH_RE.sub("", text.replace("\u00a0", " "))
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_for_conservative_comparison(text: str, *, keep_wrap_hyphen: bool = False) -> str:
    """Apply conservative Unicode NFKC, quote normalization, and PDF line-wrap repair."""
    nfkc = unicodedata.normalize("NFKC", text)
    replacement = r"\1-\2" if keep_wrap_hyphen else r"\1\2"
    repaired = _HYPHEN_WRAP_RE.sub(replacement, nfkc)
    unified_quotes = (
        repaired.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u00a0", " ")
    )
    unified_quotes = _ZERO_WIDTH_RE.sub("", unified_quotes)
    return re.sub(r"\s+", " ", unified_quotes).strip()


def _to_candidate_list(
    candidate_pages: dict[int, str] | list[tuple[int | None, str]],
) -> list[tuple[int | None, str]]:
    if isinstance(candidate_pages, dict):
        return [(page_num, text) for page_num, text in sorted(candidate_pages.items())]
    return list(candidate_pages)


def verify_citation(
    source_quote: str | None,
    candidate_pages: dict[int, str] | list[tuple[int | None, str]],
    *,
    probable_threshold: float | None = None,
) -> CitationVerificationResult:
    """Independently verify `source_quote` against stored page/clause source texts.

    Sequence:
    1. Missing/blank check -> MISSING_CITATION
    2. Exact whitespace-normalized substring match -> EXACT_MATCH
    3. Conservative Unicode + PDF line-wrap normalized match -> EXACT_MATCH
    4. RapidFuzz partial similarity match -> PROBABLE_MATCH (>= threshold) or UNVERIFIED (< threshold)
    """
    if source_quote is None or not source_quote.strip():
        return CitationVerificationResult(
            citation_status=CitationStatus.MISSING_CITATION,
            similarity_score=None,
            rapidfuzz_score=None,
            source_page_number=None,
            verification_notes="No usable source quotation was provided.",
        )

    candidates = [
        (page_num, text)
        for page_num, text in _to_candidate_list(candidate_pages)
        if text and text.strip()
    ]
    if not candidates:
        return CitationVerificationResult(
            citation_status=CitationStatus.UNVERIFIED,
            similarity_score=0.0,
            rapidfuzz_score=0.0,
            source_page_number=None,
            verification_notes="No source text was available for verification.",
        )

    threshold = (
        probable_threshold
        if probable_threshold is not None
        else get_settings().citation_probable_threshold
    )

    # Step 1: Exact verification after safe whitespace normalization
    exact_quote = normalize_for_exact_comparison(source_quote)
    for page_num, page_text in candidates:
        exact_source = normalize_for_exact_comparison(page_text)
        if exact_quote in exact_source:
            return CitationVerificationResult(
                citation_status=CitationStatus.EXACT_MATCH,
                similarity_score=1.0,
                rapidfuzz_score=100.0,
                source_page_number=page_num,
                matched_excerpt=source_quote,
                verification_notes="Exact substring match verified after safe whitespace normalization.",
            )

    # Step 2: Conservative normalized matching (line-wrap repair + Unicode NFKC)
    cons_quote = normalize_for_conservative_comparison(source_quote)
    cons_quote_hyphen = normalize_for_conservative_comparison(source_quote, keep_wrap_hyphen=True)
    for page_num, page_text in candidates:
        cons_source_joined = normalize_for_conservative_comparison(page_text)
        cons_source_hyphen = normalize_for_conservative_comparison(page_text, keep_wrap_hyphen=True)
        if (
            cons_quote in cons_source_joined
            or cons_quote_hyphen in cons_source_hyphen
            or cons_quote in cons_source_hyphen
        ):
            return CitationVerificationResult(
                citation_status=CitationStatus.EXACT_MATCH,
                similarity_score=1.0,
                rapidfuzz_score=100.0,
                source_page_number=page_num,
                matched_excerpt=source_quote,
                verification_notes=(
                    "Exact substring match verified after conservative Unicode and line-wrap normalization."
                ),
            )

    # Step 3: Fuzzy matching via RapidFuzz (never promoted to EXACT_MATCH)
    best_score = -1.0
    best_page: int | None = None
    best_excerpt: str | None = None

    for page_num, page_text in candidates:
        cons_source = normalize_for_conservative_comparison(page_text)
        if not cons_source:
            continue
        alignment = fuzz.partial_ratio_alignment(cons_quote, cons_source)
        if alignment is not None and alignment.score > best_score:
            best_score = float(alignment.score)
            best_page = page_num
            best_excerpt = cons_source[alignment.dest_start : alignment.dest_end]

    if best_score < 0.0:
        best_score = 0.0

    # Guard against trivially short quotes producing inflated partial ratios
    if len(cons_quote) < 6 and best_score < 100.0:
        best_score = min(best_score, threshold - 1.0)

    normalized_score = round(min(max(best_score / 100.0, 0.0), 1.0), 4)
    rounded_rf_score = round(best_score, 2)

    if best_score >= threshold:
        high_conf = best_score >= HIGH_CONFIDENCE_FUZZY_SCORE
        note = (
            f"Strong probable match (RapidFuzz={rounded_rf_score}%); human review required."
            if high_conf
            else f"Probable match (RapidFuzz={rounded_rf_score}%); human review required."
        )
        return CitationVerificationResult(
            citation_status=CitationStatus.PROBABLE_MATCH,
            similarity_score=normalized_score,
            rapidfuzz_score=rounded_rf_score,
            high_confidence_probable=high_conf,
            source_page_number=best_page,
            matched_excerpt=best_excerpt,
            verification_notes=note,
        )

    return CitationVerificationResult(
        citation_status=CitationStatus.UNVERIFIED,
        similarity_score=normalized_score,
        rapidfuzz_score=rounded_rf_score,
        high_confidence_probable=False,
        source_page_number=None,
        matched_excerpt=best_excerpt,
        verification_notes=(
            f"Citation could not be reliably verified (RapidFuzz={rounded_rf_score}% < {threshold}%)."
        ),
    )


def verify_obligation_citation(
    source_quote: str | None,
    clause: ClauseRecord,
    *,
    clause_pages: list[ClausePageRecord] | None = None,
    document_pdf_path: Path | None = None,
    probable_threshold: float | None = None,
) -> CitationVerificationResult:
    """Resolve page-level source evidence for a clause and verify `source_quote` against it."""
    candidates: list[tuple[int | None, str]] = []

    if clause_pages:
        candidates = [(cp.page_number, cp.page_text) for cp in clause_pages if cp.page_text.strip()]
    elif (
        clause.end_page is not None
        and clause.end_page > clause.page_number
        and document_pdf_path is not None
        and document_pdf_path.is_file()
    ):
        try:
            extraction = extract_pdf_pages(document_pdf_path)
            for page in extraction.pages:
                if clause.page_number <= page.page_number <= clause.end_page:
                    candidates.append((page.page_number, page.raw_text))
        except DocumentProcessingError as exc:
            logger.warning(
                "Could not read source PDF pages for clause %s: %s",
                clause.id,
                exc,
            )

    if not candidates:
        # Single-page clause reliably maps to `clause.page_number`;
        # multi-page clause without page texts uses `None` rather than fabricating a page number.
        is_single_page = clause.end_page is None or clause.end_page == clause.page_number
        resolved_page = clause.page_number if is_single_page else None
        candidates = [(resolved_page, clause.clause_text)]
        if clause.normalized_text and clause.normalized_text != clause.clause_text:
            candidates.append((resolved_page, clause.normalized_text))

    return verify_citation(
        source_quote,
        candidates,
        probable_threshold=probable_threshold,
    )
