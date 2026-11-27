"""Text normalization and regulatory clause-numbering detection utilities."""

from __future__ import annotations

import re
from collections import Counter

_DATE_LEADING_RE = re.compile(
    r"^(?:"
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{4}[./-]\d{1,2}[./-]\d{1,2}"
    r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[,\s]+\d{4}"
    r")\b",
    re.IGNORECASE,
)

_PAGE_FOOTER_RE = re.compile(
    r"^(?:page\s+\d+(?:\s+of\s+\d+)?|\d+\s*/\s*\d+|-\s*\d+\s*-|confidential)$",
    re.IGNORECASE,
)

_COMBINED_SUBCLAUSE_RE = re.compile(
    r"^(?P<num>\d{1,3}(?:\.\d{1,3})*(?:\([a-zA-Z]\))(?:\([ivxlcdmIVXLCDM]+\))?)\s+(?P<body>\S.*)$"
)

_DECIMAL_MULTI_RE = re.compile(
    r"^(?P<num>\d{1,3}(?:\.\d{1,3})+)\.?\s+(?P<body>\S.*)$"
)

_DECIMAL_TOP_RE = re.compile(
    r"^(?P<num>\d{1,2})\s+(?P<body>[A-Z][A-Za-z0-9 ,;:'\"()/\-&]+)$"
)

_NUMBERED_PARA_RE = re.compile(
    r"^(?P<num>\d{1,3})\.\s+(?P<body>\S.*)$"
)

_ROMAN_SUBCLAUSE_RE = re.compile(
    r"^(?P<num>\((?:i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii|xiii|xiv|xv)\))\s+(?P<body>\S.*)$",
    re.IGNORECASE,
)

_ALPHA_SUBCLAUSE_RE = re.compile(
    r"^(?P<num>\([a-z]\))\s+(?P<body>\S.*)$"
)

_UNIT_FOLLOWERS_RE = re.compile(
    r"^(?:%|percent|per\s+cent|crore|crores|lakh|lakhs|million|billion|"
    r"rs\.?|inr|usd|eur|days?|months?|years?|hours?|weeks?|bps)\b",
    re.IGNORECASE,
)


def normalize_line_endings(text: str) -> str:
    """Normalize CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalize_whitespace(text: str) -> str:
    """Collapse repeated whitespace into single spaces and trim surrounding whitespace."""
    return re.sub(r"\s+", " ", text).strip()


def repair_line_break_artifacts(text: str) -> str:
    """Repair hyphenated word wraps across line breaks without altering numbers or dates."""
    return re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)


def detect_repeated_headers_footers(pages_raw_text: list[str]) -> set[str]:
    """Identify short repeated header/footer lines appearing across most pages.

    Conservative by design: only triggers for 3+ pages, short lines (<= 90 chars),
    and skips lines that resemble clause headings or obligation sentences.
    """
    if len(pages_raw_text) < 3:
        return set()

    edge_line_counts: Counter[str] = Counter()
    for raw_text in pages_raw_text:
        lines = [
            re.sub(r"\s+", " ", ln).strip()
            for ln in normalize_line_endings(raw_text).split("\n")
            if ln.strip()
        ]
        if not lines:
            continue
        candidates = set(lines[:2] + lines[-2:])
        for line in candidates:
            if len(line) <= 90:
                edge_line_counts[line] += 1

    min_occurrences = max(3, int(len(pages_raw_text) * 0.6))
    repeated: set[str] = set()
    for line, count in edge_line_counts.items():
        if count < min_occurrences:
            continue
        if _PAGE_FOOTER_RE.match(line):
            repeated.add(line)
            continue
        # Never strip lines that look like clauses or full obligation sentences
        if detect_decimal_clause(line) or detect_numbered_paragraph(line):
            continue
        if len(line.split()) <= 10 and not line.endswith("."):
            repeated.add(line)
    return repeated


def normalize_page_text(
    raw_text: str,
    repeated_headers_footers: set[str] | None = None,
) -> str:
    """Normalize page text while preserving line structure, clause numbers, dates, and punctuation."""
    text = normalize_line_endings(raw_text)
    if repeated_headers_footers:
        kept_lines: list[str] = []
        for line in text.split("\n"):
            collapsed = re.sub(r"\s+", " ", line).strip()
            if collapsed and collapsed in repeated_headers_footers:
                continue
            kept_lines.append(line)
        text = "\n".join(kept_lines)

    text = repair_line_break_artifacts(text)

    normalized_lines: list[str] = []
    blank_streak = 0
    for line in text.split("\n"):
        cleaned_line = re.sub(r"[ \t]+", " ", line).strip()
        if not cleaned_line:
            blank_streak += 1
            if blank_streak == 1 and normalized_lines:
                normalized_lines.append("")
        else:
            blank_streak = 0
            normalized_lines.append(cleaned_line)

    return "\n".join(normalized_lines).strip()


def normalize_clause_text(raw_clause_text: str) -> str:
    """Normalize a multi-line clause into clean single-spaced text preserving punctuation and numbers."""
    repaired = repair_line_break_artifacts(normalize_line_endings(raw_clause_text))
    return normalize_whitespace(repaired)


def is_likely_date(line: str) -> bool:
    """Return True if a line begins with a date expression that could mimic numbering."""
    return bool(_DATE_LEADING_RE.match(line.strip()))


def is_likely_table_row(line: str) -> bool:
    """Return True if a line strongly resembles a multi-column table row rather than prose."""
    stripped = line.strip()
    if stripped.count("|") >= 2 or stripped.count("\t") >= 2:
        return True
    if re.search(r"\s{3,}", stripped) and len(re.split(r"\s{3,}", stripped)) >= 3:
        return True
    return False


def detect_combined_subclause(line: str) -> tuple[str, str] | None:
    """Detect combined nested markers such as `4.1(a)` or `4.1(a)(i)`."""
    stripped = line.strip()
    if is_likely_date(stripped) or is_likely_table_row(stripped):
        return None
    match = _COMBINED_SUBCLAUSE_RE.match(stripped)
    if not match:
        return None
    return match.group("num"), match.group("body").strip()


def detect_decimal_clause(line: str) -> tuple[str, str] | None:
    """Detect decimal clause numbering such as `1`, `1.1`, `1.1.1`, `2.3.4`."""
    stripped = line.strip()
    if not stripped or is_likely_date(stripped) or is_likely_table_row(stripped):
        return None

    multi_match = _DECIMAL_MULTI_RE.match(stripped)
    if multi_match:
        num = multi_match.group("num")
        body = multi_match.group("body").strip()
        if _UNIT_FOLLOWERS_RE.match(body):
            return None
        return num, body

    top_match = _DECIMAL_TOP_RE.match(stripped)
    if top_match:
        num = top_match.group("num")
        body = top_match.group("body").strip()
        if _UNIT_FOLLOWERS_RE.match(body):
            return None
        return num, body

    return None


def detect_alphabetic_subclause(line: str) -> tuple[str, str] | None:
    """Detect alphabetic subclause markers such as `(a)`, `(b)`, `(c)`."""
    stripped = line.strip()
    if not stripped or is_likely_table_row(stripped):
        return None
    match = _ALPHA_SUBCLAUSE_RE.match(stripped)
    if not match:
        return None
    return match.group("num").lower(), match.group("body").strip()


def detect_roman_subclause(line: str) -> tuple[str, str] | None:
    """Detect Roman numeral subclause markers such as `(i)`, `(ii)`, `(iii)`."""
    stripped = line.strip()
    if not stripped or is_likely_table_row(stripped):
        return None
    match = _ROMAN_SUBCLAUSE_RE.match(stripped)
    if not match:
        return None
    return match.group("num").lower(), match.group("body").strip()


def detect_numbered_paragraph(line: str) -> tuple[str, str] | None:
    """Detect numbered paragraphs such as `1.`, `2.`, `3.` while avoiding dates and table rows."""
    stripped = line.strip()
    if not stripped or is_likely_date(stripped) or is_likely_table_row(stripped):
        return None
    match = _NUMBERED_PARA_RE.match(stripped)
    if not match:
        return None
    num = f"{match.group('num')}."
    body = match.group("body").strip()
    if _UNIT_FOLLOWERS_RE.match(body):
        return None
    return num, body
