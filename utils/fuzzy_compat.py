"""Fuzzy string matching compatibility layer.

Uses `rapidfuzz` if installed, or gracefully falls back to a pure-Python
implementation using the built-in `difflib` module.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any

try:
    from rapidfuzz import fuzz as _rf_fuzz
    _HAS_RAPIDFUZZ = True
except ImportError:
    _rf_fuzz = None
    _HAS_RAPIDFUZZ = False


@dataclass(frozen=True)
class FuzzyAlignment:
    score: float
    dest_start: int
    dest_end: int


class _FuzzFallback:
    """Pure-Python drop-in replacement for the rapidfuzz methods used across the codebase."""

    @staticmethod
    def partial_ratio_alignment(s1: str, s2: str) -> FuzzyAlignment | None:
        if not s1 or not s2:
            return None
        s1_len = len(s1)
        s2_len = len(s2)
        if s1_len > s2_len:
            s1, s2 = s2, s1
            s1_len, s2_len = s2_len, s1_len

        matcher = difflib.SequenceMatcher(None, s1, s2)
        match = matcher.find_longest_match(0, s1_len, 0, s2_len)
        if match.size == 0:
            return FuzzyAlignment(score=0.0, dest_start=0, dest_end=0)

        # Slide a window of ~s1_len across the region anchored by the longest match
        # so missing words before or after the anchor still align like RapidFuzz partial_ratio.
        best_score = 0.0
        best_start = match.b
        best_end = min(s2_len, match.b + s1_len)
        min_start = max(0, match.b - (s1_len - match.size) - 12)
        max_start = min(max(0, s2_len - s1_len), match.b + 4)

        for start in range(min_start, max_start + 1):
            end = min(s2_len, start + s1_len + 12)
            candidate = s2[start:end]
            score = difflib.SequenceMatcher(None, s1, candidate).ratio() * 100.0
            if score > best_score:
                best_score = score
                best_start = start
                best_end = end
            # Also check exact s1_len window
            end_exact = min(s2_len, start + s1_len)
            cand_exact = s2[start:end_exact]
            score_exact = difflib.SequenceMatcher(None, s1, cand_exact).ratio() * 100.0
            if score_exact > best_score:
                best_score = score_exact
                best_start = start
                best_end = end_exact

        return FuzzyAlignment(score=round(best_score, 2), dest_start=best_start, dest_end=best_end)

    @staticmethod
    def partial_ratio(s1: str, s2: str) -> float:
        alignment = _FuzzFallback.partial_ratio_alignment(s1, s2)
        return alignment.score if alignment else 0.0

    @staticmethod
    def token_sort_ratio(s1: str, s2: str) -> float:
        if not s1 and not s2:
            return 100.0
        if not s1 or not s2:
            return 0.0
        t1 = " ".join(sorted(s1.split()))
        t2 = " ".join(sorted(s2.split()))
        return round(difflib.SequenceMatcher(None, t1, t2).ratio() * 100.0, 2)

    @staticmethod
    def ratio(s1: str, s2: str) -> float:
        if not s1 and not s2:
            return 100.0
        if not s1 or not s2:
            return 0.0
        return round(difflib.SequenceMatcher(None, s1, s2).ratio() * 100.0, 2)


if _HAS_RAPIDFUZZ and _rf_fuzz is not None:
    fuzz: Any = _rf_fuzz
else:
    fuzz = _FuzzFallback()
