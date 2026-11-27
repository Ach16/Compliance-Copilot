"""Stage 3 tests for hierarchical rule-based regulatory clause extraction."""

from __future__ import annotations

from core.extract import ExtractedPage, parse_clauses_from_pages


def _make_pages(raw_pages: list[str]) -> list[ExtractedPage]:
    return [
        ExtractedPage(
            page_number=idx,
            raw_text=text,
            normalized_text=text,
            character_count=len(text.strip()),
        )
        for idx, text in enumerate(raw_pages, start=1)
    ]


def test_hierarchical_decimal_alpha_roman_and_continuation() -> None:
    """Detect 4 -> 4.1 -> (a) -> (i), nested 4.1.1, and merge continuation lines."""
    pages = _make_pages(
        [
            "Circular Preamble on Data Governance\n"
            "\n"
            "4 Customer Due Diligence\n"
            "4.1 Entities shall verify customer identity\n"
            "prior to establishing any business relationship.\n"
            "4.1.1 Identity verification shall be logged.\n"
            "(a) Collect Officially Valid Documents.\n"
            "(i) Verify document validity digitally.\n"
            "(ii) Retain audit proof for five years.\n"
            "(b) Perform enhanced due diligence for high-risk accounts."
        ]
    )

    result = parse_clauses_from_pages(pages)
    clauses = result.clauses
    by_num = {c.clause_number: c for c in clauses if c.clause_number is not None}

    assert result.unnumbered_paragraphs == 1
    assert clauses[0].clause_type == "unnumbered_paragraph"
    assert "Circular Preamble" in clauses[0].raw_text

    assert by_num["4"].parent_clause_number is None
    assert by_num["4.1"].parent_clause_number == "4"
    assert "prior to establishing any business relationship." in by_num["4.1"].raw_text
    assert by_num["4.1.1"].parent_clause_number == "4.1"
    assert by_num["(a)"].parent_clause_number == "4.1.1"
    assert by_num["(i)"].parent_clause_number == "(a)"
    assert by_num["(ii)"].parent_clause_number == "(a)"
    assert by_num["(b)"].parent_clause_number == "4.1.1"


def test_combined_subclauses_and_numbered_paragraphs() -> None:
    """Detect combined markers like 2.3.4, 4.1(a), 4.1(a)(i) and numbered paragraphs."""
    pages = _make_pages(
        [
            "2.3.4 Reporting Controls\n"
            "1. Weekly incident reports must be filed.\n"
            "2. Monthly board summaries are required.\n"
            "4.1 Governance Framework\n"
            "4.1(a) Board Committee Charter\n"
            "4.1(a)(i) Quorum shall consist of three directors."
        ]
    )

    result = parse_clauses_from_pages(pages)
    by_num = {c.clause_number: c for c in result.clauses}

    assert by_num["2.3.4"].clause_type == "decimal"
    assert by_num["1."].clause_type == "numbered_paragraph"
    assert by_num["1."].parent_clause_number == "2.3.4"
    assert by_num["2."].parent_clause_number == "2.3.4"
    assert by_num["4.1(a)"].parent_clause_number == "4.1"
    assert by_num["4.1(a)(i)"].parent_clause_number == "4.1(a)"


def test_cross_page_clause_and_dates_not_misclassified() -> None:
    """Clauses spanning page boundaries retain start/end pages; dates are not clauses."""
    pages = _make_pages(
        [
            "25.02.2016 Circular Effective Notice\n"
            "1.1 Entities shall submit compliance returns on or before\n"
            "31.03.2026 in the prescribed format.",
            "along with board-approved remediation timelines\n"
            "01/04/2026 onwards without exception.\n"
            "1.2 Penalties apply for delayed filings.",
        ]
    )

    result = parse_clauses_from_pages(pages)
    numbered = [c for c in result.clauses if c.clause_number is not None]

    # Dates 25.02.2016, 31.03.2026, 01/04/2026 must NOT become clause numbers
    assert [c.clause_number for c in numbered] == ["1.1", "1.2"]
    assert numbered[0].start_page == 1
    assert numbered[0].end_page == 2
    assert "along with board-approved remediation timelines" in numbered[0].raw_text
    assert "01/04/2026 onwards without exception." in numbered[0].raw_text
    assert numbered[1].start_page == 2
    assert numbered[1].end_page == 2


def test_repeated_subclause_letters_link_to_distinct_parents() -> None:
    """Separate `(a)` subclauses under 4.1 and 4.2 link their `(i)` children cleanly."""
    pages = _make_pages(
        [
            "4.1 First Section\n"
            "(a) First alpha\n"
            "(i) First roman\n"
            "4.2 Second Section\n"
            "(a) Second alpha\n"
            "(i) Second roman"
        ]
    )
    result = parse_clauses_from_pages(pages)
    clauses = result.clauses

    first_alpha_idx = 1
    first_roman = clauses[2]
    second_alpha_idx = 4
    second_roman = clauses[5]

    assert first_roman.parent_index == first_alpha_idx
    assert second_roman.parent_index == second_alpha_idx
