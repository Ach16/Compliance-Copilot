"""Stage 5 unit tests for independent Python citation verification and page resolution."""

from __future__ import annotations

from core.citation_verifier import verify_citation, verify_obligation_citation
from database.schemas import CitationStatus, ClausePageRecord, ClauseRecord, generate_uuid


def test_exact_match_and_whitespace_line_break_unicode_variants() -> None:
    """Exact quote, line breaks, extra spaces, NBSP, and PDF hyphen-wraps verify as EXACT_MATCH."""
    source_pages = {
        1: (
            "4.1 Every\u00a0regulated entity shall establish a board-\napproved "
            "information\u200b security policy and review\r\nsuch policy at least annually."
        )
    }

    # 1. Exact quotation
    r1 = verify_citation(
        "Every regulated entity shall establish a board-approved information security policy",
        source_pages,
    )
    assert r1.citation_status == CitationStatus.EXACT_MATCH
    assert r1.similarity_score == 1.0
    assert r1.source_page_number == 1

    # 2. Different line breaks + repeated whitespace + NBSP
    r2 = verify_citation(
        "information   security\npolicy   and\u00a0review   such policy at least annually.",
        source_pages,
    )
    assert r2.citation_status == CitationStatus.EXACT_MATCH
    assert r2.source_page_number == 1

    # 3. Smart quotes / Unicode NFKC normalization
    r3 = verify_citation(
        "“board-approved”",
        {1: 'Entities must have a "board-approved" policy.'},
    )
    assert r3.citation_status == CitationStatus.EXACT_MATCH


def test_fuzzy_matches_never_become_exact_match() -> None:
    """Minor punctuation or wording diffs yield PROBABLE_MATCH (>=90) or UNVERIFIED (<90)."""
    source = {
        2: (
            "Every regulated entity shall submit quarterly cyber incident compliance "
            "reports to the supervisory department within fifteen days of quarter end."
        )
    }

    # Minor punctuation/single-word difference -> strong probable match, NOT Exact Match
    strong_fuzzy = verify_citation(
        "Every regulated entity shall submit quarterly cyber incident compliance reports to supervisory department within fifteen days of quarter end.",
        source,
        probable_threshold=90.0,
    )
    assert strong_fuzzy.citation_status == CitationStatus.PROBABLE_MATCH
    assert strong_fuzzy.citation_status != CitationStatus.EXACT_MATCH
    assert strong_fuzzy.similarity_score is not None
    assert strong_fuzzy.similarity_score >= 0.90
    assert strong_fuzzy.source_page_number == 2

    # Weak fuzzy / incorrect quotation -> UNVERIFIED
    weak_fuzzy = verify_citation(
        "Entities may optionally publish marketing brochures every five years.",
        source,
        probable_threshold=90.0,
    )
    assert weak_fuzzy.citation_status == CitationStatus.UNVERIFIED
    assert weak_fuzzy.source_page_number is None


def test_missing_quotation_returns_missing_citation() -> None:
    """None or blank source quotation returns MISSING_CITATION."""
    for blank in (None, "", "   \n"):
        res = verify_citation(blank, {1: "Some regulatory clause."})
        assert res.citation_status == CitationStatus.MISSING_CITATION
        assert res.similarity_score is None
        assert res.source_page_number is None


def test_multipage_clause_resolves_actual_quotation_page() -> None:
    """When a clause spans pages 3-5 and quote appears on page 5, resolved page is 5."""
    doc_id = generate_uuid()
    clause_id = generate_uuid()
    clause = ClauseRecord(
        id=clause_id,
        document_id=doc_id,
        clause_number="7.2",
        page_number=3,
        end_page=5,
        clause_text=(
            "7.2 Governance controls begin here.\n"
            "Boards must oversee risk tolerance.\n"
            "The Chief Compliance Officer shall certify remediation within 30 days."
        ),
        created_at="2026-01-01T00:00:00+00:00",
    )
    clause_pages = [
        ClausePageRecord(
            id=generate_uuid(),
            clause_id=clause_id,
            document_id=doc_id,
            page_number=3,
            page_text="7.2 Governance controls begin here.",
            created_at="2026-01-01T00:00:00+00:00",
        ),
        ClausePageRecord(
            id=generate_uuid(),
            clause_id=clause_id,
            document_id=doc_id,
            page_number=4,
            page_text="Boards must oversee risk tolerance.",
            created_at="2026-01-01T00:00:00+00:00",
        ),
        ClausePageRecord(
            id=generate_uuid(),
            clause_id=clause_id,
            document_id=doc_id,
            page_number=5,
            page_text="The Chief Compliance Officer shall certify remediation within 30 days.",
            created_at="2026-01-01T00:00:00+00:00",
        ),
    ]

    res = verify_obligation_citation(
        "The Chief Compliance Officer shall certify remediation within 30 days.",
        clause,
        clause_pages=clause_pages,
    )
    assert res.citation_status == CitationStatus.EXACT_MATCH
    assert res.source_page_number == 5
