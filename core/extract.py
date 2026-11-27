"""Page-by-page PDF text extraction and rule-based hierarchical clause parsing (Stage 3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf
from pydantic import BaseModel, Field

from config.settings import get_settings
from utils.exceptions import DocumentProcessingError
from utils.logger import get_logger
from utils.text_utils import (
    detect_alphabetic_subclause,
    detect_combined_subclause,
    detect_decimal_clause,
    detect_numbered_paragraph,
    detect_repeated_headers_footers,
    detect_roman_subclause,
    normalize_clause_text,
    normalize_line_endings,
    normalize_page_text,
)

logger = get_logger("core.extract")


class ExtractedPage(BaseModel):
    """Extracted raw and normalized text for a single 1-based PDF page."""

    page_number: int = Field(ge=1)
    raw_text: str
    normalized_text: str
    character_count: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class PDFExtractionResult(BaseModel):
    """Structured result of page-by-page PyMuPDF text extraction."""

    pages: list[ExtractedPage]
    total_pages: int = Field(ge=0)
    pages_with_text: int = Field(ge=0)
    total_characters: int = Field(ge=0)
    ocr_required: bool = False
    warnings: list[str] = Field(default_factory=list)


class ParsedClause(BaseModel):
    """Structured clause extracted from PDF text before database persistence."""

    clause_number: str | None = None
    parent_clause_number: str | None = None
    parent_index: int | None = None
    clause_type: str
    raw_text: str
    normalized_text: str
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    sequence_order: int = Field(ge=0)
    page_texts: dict[int, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ClauseExtractionResult(BaseModel):
    """Result of hierarchical clause parsing across extracted PDF pages."""

    clauses: list[ParsedClause]
    total_clauses: int = Field(ge=0)
    numbered_clauses: int = Field(ge=0)
    unnumbered_paragraphs: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


def extract_pdf_pages(
    pdf_path: Path,
    *,
    min_chars_per_page: int | None = None,
) -> PDFExtractionResult:
    """Open a PDF with PyMuPDF and extract raw + normalized text page by page."""
    resolved = Path(pdf_path).resolve()
    threshold = (
        min_chars_per_page
        if min_chars_per_page is not None
        else get_settings().min_text_chars_per_page
    )

    doc: pymupdf.Document | None = None
    try:
        doc = pymupdf.open(str(resolved))
        if doc.is_encrypted:
            raise DocumentProcessingError(
                "PDF document is password-protected or encrypted and cannot be processed."
            )

        raw_pages: list[tuple[int, str]] = []
        for page_idx in range(len(doc)):
            page = doc[page_idx]
            raw_text = page.get_text("text") or ""
            raw_pages.append((page_idx + 1, raw_text))
    except DocumentProcessingError:
        raise
    except Exception as exc:
        logger.exception("Failed to read PDF '%s': %s", resolved, exc)
        raise DocumentProcessingError(
            f"Corrupted or unreadable PDF document '{resolved.name}': {exc}"
        ) from exc
    finally:
        if doc is not None:
            doc.close()

    total_pages = len(raw_pages)
    if total_pages == 0:
        return PDFExtractionResult(
            pages=[],
            total_pages=0,
            pages_with_text=0,
            total_characters=0,
            ocr_required=True,
            warnings=["OCR_REQUIRED: PDF contains 0 pages."],
        )

    repeated_headers = detect_repeated_headers_footers([raw for _, raw in raw_pages])
    pages: list[ExtractedPage] = []
    overall_warnings: list[str] = []
    pages_meeting_threshold = 0
    pages_with_any_text = 0
    total_chars = 0

    for page_num, raw_text in raw_pages:
        page_warnings: list[str] = []
        norm_text = normalize_page_text(raw_text, repeated_headers_footers=repeated_headers)
        char_count = len(norm_text.strip())
        total_chars += char_count

        if char_count == 0:
            msg = f"Page {page_num} contains no extractable text."
            page_warnings.append(msg)
            overall_warnings.append(msg)
        else:
            pages_with_any_text += 1
            if char_count >= threshold:
                pages_meeting_threshold += 1
            else:
                msg = (
                    f"Page {page_num} has low extractable text ({char_count} chars < {threshold})."
                )
                page_warnings.append(msg)

        pages.append(
            ExtractedPage(
                page_number=page_num,
                raw_text=raw_text,
                normalized_text=norm_text,
                character_count=char_count,
                warnings=page_warnings,
            )
        )

    avg_chars = total_chars / total_pages
    majority_sparse = pages_meeting_threshold < (total_pages / 2.0)
    ocr_required = total_chars == 0 or (majority_sparse and avg_chars < threshold)

    if ocr_required:
        ocr_msg = (
            f"OCR_REQUIRED: Document appears to be scanned or image-only "
            f"(total_chars={total_chars}, pages_with_text={pages_with_any_text}/{total_pages})."
        )
        overall_warnings.append(ocr_msg)
        logger.warning("%s (%s)", ocr_msg, resolved.name)

    return PDFExtractionResult(
        pages=pages,
        total_pages=total_pages,
        pages_with_text=pages_with_any_text,
        total_characters=total_chars,
        ocr_required=ocr_required,
        warnings=overall_warnings,
    )


def _strip_combined_parent(clause_number: str) -> str | None:
    """Derive immediate parent label for combined markers like `4.1(a)(i)` -> `4.1(a)`."""
    if clause_number.endswith(")") and "(" in clause_number:
        last_open = clause_number.rfind("(")
        prefix = clause_number[:last_open].strip()
        return prefix or None
    return None


def _strip_decimal_parent(clause_number: str) -> str | None:
    """Derive immediate parent label for decimal markers like `4.1.2` -> `4.1`."""
    cleaned = clause_number.rstrip(".")
    if "." not in cleaned:
        return None
    return cleaned.rsplit(".", 1)[0]


def _classify_line_marker(
    line: str,
    last_alpha_letter: str | None,
) -> tuple[str, str, str] | None:
    """Return `(clause_number, clause_type, line_text)` if `line` opens a clause."""
    combined = detect_combined_subclause(line)
    if combined:
        num, _ = combined
        return num, "combined_subclause", line

    decimal = detect_decimal_clause(line)
    if decimal:
        num, _ = decimal
        return num, "decimal", line

    numbered = detect_numbered_paragraph(line)
    if numbered:
        num, _ = numbered
        return num, "numbered_paragraph", line

    alpha = detect_alphabetic_subclause(line)
    roman = detect_roman_subclause(line)

    # Disambiguate `(i)`, `(v)`, `(x)` when continuing an alphabetic sequence (e.g., `(h)` -> `(i)`)
    if alpha and roman:
        letter = alpha[0][1]
        if last_alpha_letter and ord(letter) == ord(last_alpha_letter) + 1:
            return alpha[0], "alphabetic_subclause", line
        return roman[0], "roman_subclause", line

    if roman:
        return roman[0], "roman_subclause", line
    if alpha:
        return alpha[0], "alphabetic_subclause", line

    return None


def parse_clauses_from_pages(pages: list[ExtractedPage]) -> ClauseExtractionResult:
    """Parse hierarchical clauses and unnumbered paragraphs across 1-based extracted pages."""
    clauses: list[ParsedClause] = []
    warnings: list[str] = []

    # Active context tracking for parent-child resolution
    by_number: dict[str, int] = {}
    last_decimal_idx: int | None = None
    last_numbered_idx: int | None = None
    last_alpha_idx: int | None = None
    last_alpha_letter: str | None = None
    active_idx: int | None = None
    unnumbered_buffer: list[str] = []
    unnumbered_page_texts: dict[int, list[str]] = {}
    unnumbered_start_page: int | None = None
    unnumbered_end_page: int | None = None

    def flush_unnumbered() -> None:
        nonlocal unnumbered_buffer, unnumbered_page_texts, unnumbered_start_page, unnumbered_end_page
        if not unnumbered_buffer:
            return
        raw_joined = "\n".join(unnumbered_buffer).strip()
        if raw_joined:
            clauses.append(
                ParsedClause(
                    clause_number=None,
                    parent_clause_number=None,
                    parent_index=None,
                    clause_type="unnumbered_paragraph",
                    raw_text=raw_joined,
                    normalized_text=normalize_clause_text(raw_joined),
                    start_page=unnumbered_start_page or 1,
                    end_page=unnumbered_end_page or unnumbered_start_page or 1,
                    sequence_order=len(clauses),
                    page_texts={
                        p: "\n".join(lines_list)
                        for p, lines_list in unnumbered_page_texts.items()
                    },
                )
            )
        unnumbered_buffer = []
        unnumbered_page_texts = {}
        unnumbered_start_page = None
        unnumbered_end_page = None

    for page in pages:
        page_num = page.page_number
        # Use normalized_text lines if available so detected repeated headers are skipped,
        # while retaining exact original lines when repeated headers are absent.
        source_text = page.normalized_text if page.normalized_text else normalize_line_endings(page.raw_text)
        lines = source_text.split("\n")

        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                # Blank lines terminate unnumbered preamble paragraphs,
                # but do not prematurely split an active numbered clause across PDF breaks.
                if active_idx is None:
                    flush_unnumbered()
                continue

            marker = _classify_line_marker(stripped, last_alpha_letter)
            if marker is None:
                if active_idx is not None:
                    current = clauses[active_idx]
                    current.raw_text = f"{current.raw_text}\n{stripped}"
                    current.normalized_text = normalize_clause_text(current.raw_text)
                    current.end_page = max(current.end_page, page_num)
                    prev_page_text = current.page_texts.get(page_num, "")
                    current.page_texts[page_num] = (
                        f"{prev_page_text}\n{stripped}" if prev_page_text else stripped
                    )
                else:
                    if unnumbered_start_page is None:
                        unnumbered_start_page = page_num
                    unnumbered_end_page = page_num
                    unnumbered_buffer.append(stripped)
                    unnumbered_page_texts.setdefault(page_num, []).append(stripped)
                continue

            # New numbered/subclause marker starts
            flush_unnumbered()
            clause_num, clause_type, line_text = marker
            parent_idx: int | None = None
            parent_num: str | None = None
            clause_warnings: list[str] = []

            if clause_type == "combined_subclause":
                candidate_parent = _strip_combined_parent(clause_num)
                if candidate_parent and candidate_parent in by_number:
                    parent_idx = by_number[candidate_parent]
                    parent_num = clauses[parent_idx].clause_number
                else:
                    # Try stripping one more level (e.g., 4.1(a)(i) -> 4.1 if 4.1(a) absent)
                    fallback_parent = (
                        _strip_combined_parent(candidate_parent)
                        if candidate_parent
                        else None
                    )
                    if fallback_parent and fallback_parent in by_number:
                        parent_idx = by_number[fallback_parent]
                        parent_num = clauses[parent_idx].clause_number
                        msg = (
                            f"Direct parent '{candidate_parent}' missing for '{clause_num}'; "
                            f"linked to '{parent_num}'."
                        )
                        clause_warnings.append(msg)
                        warnings.append(msg)
                    elif candidate_parent:
                        msg = (
                            f"Parent clause '{candidate_parent}' not found for '{clause_num}'; "
                            "leaving parent_clause_id NULL."
                        )
                        clause_warnings.append(msg)
                        warnings.append(msg)
                        logger.warning(msg)

                last_alpha_idx = len(clauses)
                if "(" in clause_num:
                    inner = clause_num.split("(")[1].rstrip(")").lower()
                    last_alpha_letter = inner if len(inner) == 1 and inner.isalpha() else None

            elif clause_type == "decimal":
                last_alpha_idx = None
                last_alpha_letter = None
                candidate_parent = _strip_decimal_parent(clause_num)
                if candidate_parent:
                    if candidate_parent in by_number:
                        parent_idx = by_number[candidate_parent]
                        parent_num = clauses[parent_idx].clause_number
                    else:
                        msg = (
                            f"Parent clause '{candidate_parent}' not found for '{clause_num}'; "
                            "leaving parent_clause_id NULL."
                        )
                        clause_warnings.append(msg)
                        warnings.append(msg)
                        logger.warning(msg)
                else:
                    last_numbered_idx = None

            elif clause_type == "numbered_paragraph":
                last_alpha_idx = None
                last_alpha_letter = None
                if last_decimal_idx is not None:
                    parent_idx = last_decimal_idx
                    parent_num = clauses[parent_idx].clause_number

            elif clause_type == "alphabetic_subclause":
                if last_numbered_idx is not None and (
                    last_decimal_idx is None or last_numbered_idx > last_decimal_idx
                ):
                    parent_idx = last_numbered_idx
                elif last_decimal_idx is not None:
                    parent_idx = last_decimal_idx
                if parent_idx is not None:
                    parent_num = clauses[parent_idx].clause_number
                else:
                    msg = (
                        f"No enclosing parent clause found for subclause '{clause_num}' "
                        f"on page {page_num}; leaving parent_clause_id NULL."
                    )
                    clause_warnings.append(msg)
                    warnings.append(msg)
                    logger.warning(msg)
                last_alpha_idx = len(clauses)
                last_alpha_letter = clause_num.strip("()").lower()

            elif clause_type == "roman_subclause":
                if last_alpha_idx is not None:
                    parent_idx = last_alpha_idx
                elif last_numbered_idx is not None and (
                    last_decimal_idx is None or last_numbered_idx > last_decimal_idx
                ):
                    parent_idx = last_numbered_idx
                elif last_decimal_idx is not None:
                    parent_idx = last_decimal_idx

                if parent_idx is not None:
                    parent_num = clauses[parent_idx].clause_number
                else:
                    msg = (
                        f"No enclosing parent clause found for Roman subclause '{clause_num}' "
                        f"on page {page_num}; leaving parent_clause_id NULL."
                    )
                    clause_warnings.append(msg)
                    warnings.append(msg)
                    logger.warning(msg)

            new_idx = len(clauses)
            clauses.append(
                ParsedClause(
                    clause_number=clause_num,
                    parent_clause_number=parent_num,
                    parent_index=parent_idx,
                    clause_type=clause_type,
                    raw_text=line_text,
                    normalized_text=normalize_clause_text(line_text),
                    start_page=page_num,
                    end_page=page_num,
                    sequence_order=new_idx,
                    page_texts={page_num: line_text},
                    warnings=clause_warnings,
                )
            )
            active_idx = new_idx

            # Register lookup keys for subsequent child resolution
            by_number[clause_num] = new_idx
            by_number[clause_num.rstrip(".")] = new_idx
            if clause_type == "decimal":
                last_decimal_idx = new_idx
            elif clause_type == "numbered_paragraph":
                last_numbered_idx = new_idx

    flush_unnumbered()

    numbered_count = sum(1 for c in clauses if c.clause_number is not None)
    unnumbered_count = len(clauses) - numbered_count

    return ClauseExtractionResult(
        clauses=clauses,
        total_clauses=len(clauses),
        numbered_clauses=numbered_count,
        unnumbered_paragraphs=unnumbered_count,
        warnings=warnings,
    )


def extract_obligations(clauses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract structured compliance obligations from regulatory clauses (Stage 4)."""
    raise NotImplementedError("Obligation extraction will be implemented in a subsequent stage.")
