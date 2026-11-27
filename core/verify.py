"""Regulatory citation verification module exports."""

from core.citation_verifier import (
    CitationVerificationResult,
    normalize_for_conservative_comparison,
    normalize_for_exact_comparison,
    verify_citation,
    verify_obligation_citation,
)

__all__ = [
    "CitationVerificationResult",
    "normalize_for_conservative_comparison",
    "normalize_for_exact_comparison",
    "verify_citation",
    "verify_obligation_citation",
]
