"""Tests for structure-aware internal policy and control chunking (Stage 6)."""

from __future__ import annotations

from core.policy_chunker import chunk_policy_text


def test_chunker_detects_headings_and_preserves_sections_and_pages() -> None:
    pages = [
        (
            1,
            "1. Access Governance\n"
            "All user accounts shall be provisioned based on least privilege.\n\n"
            "1.1 Password Complexity\n"
            "Minimum passphrase length shall be 14 characters.\n",
        ),
        (
            2,
            "Section 2: Logging and Monitoring\n"
            "Security audit logs shall be retained in tamper-evident storage for 180 days.\n",
        ),
    ]

    chunks = chunk_policy_text(pages, target_tokens=120, overlap_tokens=20)
    assert len(chunks) >= 3

    sec1 = next(c for c in chunks if c.section_number == "1")
    assert sec1.section_title == "Access Governance"
    assert sec1.page_number == 1

    sec11 = next(c for c in chunks if c.section_number == "1.1")
    assert "14 characters" in sec11.chunk_text

    sec2 = next(c for c in chunks if c.section_number == "2")
    assert sec2.page_number == 2
    assert "180 days" in sec2.chunk_text


def test_chunker_respects_size_and_overlap_for_long_sections() -> None:
    sentences = [
        f"Requirement clause {i}: Every business division must maintain documented backup procedures."
        for i in range(1, 35)
    ]
    pages = [(3, "2. Business Continuity\n" + " ".join(sentences))]

    chunks = chunk_policy_text(pages, target_tokens=80, overlap_tokens=20)
    assert len(chunks) > 2
    assert all(c.section_number == "2" for c in chunks)
    assert all(c.page_number == 3 for c in chunks)
    # Adjacent chunks should share some overlapping text
    tail_words = chunks[0].chunk_text.split()[-6:]
    assert any(word in chunks[1].chunk_text for word in tail_words)
    assert len({c.chunk_hash for c in chunks}) == len(chunks)


def test_chunker_handles_empty_input_gracefully() -> None:
    assert chunk_policy_text([]) == []
    assert chunk_policy_text([(1, "   \n\t  ")]) == []


def test_chunker_splits_paragraphs_when_no_headings_exist() -> None:
    p1 = "First paragraph explaining vendor due diligence checks prior to onboarding."
    p2 = "Second paragraph explaining annual security questionnaires for critical vendors."
    chunks = chunk_policy_text([(1, f"{p1}\n\n{p2}")], target_tokens=18, overlap_tokens=0)

    assert len(chunks) == 2
    assert p1 in chunks[0].chunk_text
    assert p2 in chunks[1].chunk_text


def test_chunker_keeps_control_entries_concise_and_structured() -> None:
    control_text = (
        "Control ID: CTRL-01\n"
        "Title: Daily Backup Verification\n"
        "Description: Automated checksum verification runs after every nightly database backup."
    )
    chunks = chunk_policy_text([(None, control_text)], target_tokens=500, source_type="Control")
    assert len(chunks) == 1
    assert chunks[0].page_number is None
    assert "CTRL-01" in chunks[0].chunk_text
