"""Heading-aware, page-preserving chunking for internal policies and controls (Stage 6)."""

from __future__ import annotations

import hashlib
import re

from pydantic import BaseModel, Field

from config.settings import get_settings
from utils.text_utils import is_likely_date, normalize_line_endings

_SECTION_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:Section|Article|Clause|Policy|Rule)\s+(?P<kw_num>\d+(?:\.\d+)*)\s*[:.\-]?\s*(?P<kw_title>.*)"
    r"|(?P<dec_num>\d{1,3}(?:\.\d{1,3})+)\.?\s+(?P<dec_title>\S.*)"
    r"|(?P<top_num>\d{1,2})\.\s+(?P<top_title>[A-Z][A-Za-z0-9 ,;:'\"()/\-&]+)"
    r")$"
)


class PolicyChunkData(BaseModel):
    """Structured policy chunk ready for SQLite storage and vector indexing."""

    chunk_index: int = Field(ge=0)
    section_number: str | None = None
    section_title: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    chunk_text: str = Field(min_length=1)
    chunk_hash: str


def compute_chunk_hash(chunk_text: str) -> str:
    """Compute SHA-256 hash of chunk text to avoid re-embedding unchanged chunks."""
    return hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()


def _estimate_tokens(text: str) -> int:
    return len(text.split())


def _detect_section_heading(line: str) -> tuple[str | None, str | None] | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 140 or is_likely_date(stripped):
        return None
    match = _SECTION_HEADING_RE.match(stripped)
    if match:
        if match.group("kw_num"):
            title = (match.group("kw_title") or "").strip() or stripped
            return match.group("kw_num"), title
        if match.group("dec_num"):
            title = match.group("dec_title").strip()
            # Treat short lines (<= 12 words) without trailing period as section headings
            if len(title.split()) <= 12 and not title.endswith("."):
                return match.group("dec_num"), title
            return match.group("dec_num"), None
        if match.group("top_num"):
            title = match.group("top_title").strip()
            if len(title.split()) <= 10 and not title.endswith("."):
                return match.group("top_num"), title
            return None

    # Short ALL-CAPS heading (e.g., "POLICY REVIEW AND APPROVAL")
    if (
        len(stripped.split()) <= 10
        and stripped.isupper()
        and any(c.isalpha() for c in stripped)
        and not stripped.endswith(".")
    ):
        return None, stripped.title()
    return None


def _split_into_paragraphs(pages: list[tuple[int | None, str]]) -> list[dict]:
    """Extract ordered paragraph/heading blocks retaining section context and starting page."""
    blocks: list[dict] = []
    cur_section_num: str | None = None
    cur_section_title: str | None = None

    for page_num, raw_text in pages:
        text = normalize_line_endings(raw_text)
        para_lines: list[str] = []
        para_page = page_num

        def flush_para() -> None:
            nonlocal para_lines
            if not para_lines:
                return
            joined = "\n".join(para_lines).strip()
            if joined:
                blocks.append(
                    {
                        "text": joined,
                        "page_number": para_page,
                        "section_number": cur_section_num,
                        "section_title": cur_section_title,
                    }
                )
            para_lines = []

        for line in text.split("\n"):
            stripped = line.strip()
            if not stripped:
                flush_para()
                continue

            heading = _detect_section_heading(stripped)
            if heading is not None:
                sec_num, sec_title = heading
                # Flush prior paragraph when a clear new heading appears
                if para_lines:
                    flush_para()
                if sec_num is not None:
                    cur_section_num = sec_num
                if sec_title is not None:
                    cur_section_title = sec_title
                para_page = page_num
                para_lines.append(stripped)
                continue

            if not para_lines:
                para_page = page_num
            para_lines.append(stripped)

        flush_para()

    return blocks


def _split_long_text_with_overlap(
    text: str,
    *,
    target_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Split an oversized single paragraph on sentence boundaries with token overlap."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if len(sentences) <= 1:
        words = text.split()
        step = max(1, target_tokens - overlap_tokens)
        return [
            " ".join(words[i : i + target_tokens])
            for i in range(0, len(words), step)
        ]

    chunks: list[str] = []
    current: list[str] = []
    cur_tokens = 0

    for sent in sentences:
        sent_tokens = _estimate_tokens(sent)
        if current and cur_tokens + sent_tokens > target_tokens:
            chunks.append(" ".join(current))
            # Build overlap tail from recent sentences
            overlap_buf: list[str] = []
            ov_tokens = 0
            for prev_sent in reversed(current):
                pt = _estimate_tokens(prev_sent)
                if ov_tokens + pt > overlap_tokens and overlap_buf:
                    break
                overlap_buf.insert(0, prev_sent)
                ov_tokens += pt
            current = overlap_buf
            cur_tokens = ov_tokens

        current.append(sent)
        cur_tokens += sent_tokens

    if current:
        chunks.append(" ".join(current))
    return chunks


def chunk_policy_text(
    pages: list[tuple[int | None, str]],
    *,
    target_tokens: int | None = None,
    overlap_tokens: int | None = None,
    source_type: str = "Policy",
) -> list[PolicyChunkData]:
    """Divide policy or control text into section-aware, page-preserving chunks."""
    settings = get_settings()
    eff_target = target_tokens if target_tokens is not None else settings.policy_chunk_target_tokens
    eff_overlap = (
        overlap_tokens if overlap_tokens is not None else settings.policy_chunk_overlap_tokens
    )
    eff_overlap = min(eff_overlap, max(0, eff_target // 2))

    non_empty_pages = [(p, t) for p, t in pages if t and t.strip()]
    if not non_empty_pages:
        return []

    # Control register entries are atomic unless exceeding 1.5x target size
    if source_type.lower() == "control":
        combined = "\n\n".join(t.strip() for _, t in non_empty_pages)
        first_page = non_empty_pages[0][0]
        if _estimate_tokens(combined) <= int(eff_target * 1.5):
            return [
                PolicyChunkData(
                    chunk_index=0,
                    page_number=first_page,
                    chunk_text=combined,
                    chunk_hash=compute_chunk_hash(combined),
                )
            ]

    blocks = _split_into_paragraphs(non_empty_pages)
    if not blocks:
        return []

    chunks: list[PolicyChunkData] = []
    cur_blocks: list[dict] = []
    cur_tokens = 0

    def flush_chunk() -> None:
        nonlocal cur_blocks, cur_tokens
        if not cur_blocks:
            return
        chunk_text = "\n\n".join(b["text"] for b in cur_blocks).strip()
        if chunk_text:
            first = cur_blocks[0]
            chunks.append(
                PolicyChunkData(
                    chunk_index=len(chunks),
                    section_number=first["section_number"],
                    section_title=first["section_title"],
                    page_number=first["page_number"],
                    chunk_text=chunk_text,
                    chunk_hash=compute_chunk_hash(chunk_text),
                )
            )
        cur_blocks = []
        cur_tokens = 0

    for block in blocks:
        block_tokens = _estimate_tokens(block["text"])

        if block_tokens > eff_target:
            flush_chunk()
            sub_texts = _split_long_text_with_overlap(
                block["text"],
                target_tokens=eff_target,
                overlap_tokens=eff_overlap,
            )
            for sub in sub_texts:
                chunks.append(
                    PolicyChunkData(
                        chunk_index=len(chunks),
                        section_number=block["section_number"],
                        section_title=block["section_title"],
                        page_number=block["page_number"],
                        chunk_text=sub,
                        chunk_hash=compute_chunk_hash(sub),
                    )
                )
            continue

        section_changed = (
            bool(cur_blocks)
            and block["section_number"] is not None
            and cur_blocks[-1]["section_number"] is not None
            and block["section_number"] != cur_blocks[-1]["section_number"]
        )
        page_changed = (
            bool(cur_blocks)
            and block["page_number"] is not None
            and cur_blocks[-1]["page_number"] is not None
            and block["page_number"] != cur_blocks[-1]["page_number"]
        )

        if cur_blocks and (cur_tokens + block_tokens > eff_target or section_changed or page_changed):
            prior_tail = (
                cur_blocks[-1]
                if (not section_changed and not page_changed and eff_overlap > 0)
                else None
            )
            flush_chunk()
            if prior_tail and _estimate_tokens(prior_tail["text"]) <= eff_overlap:
                cur_blocks = [prior_tail]
                cur_tokens = _estimate_tokens(prior_tail["text"])

        cur_blocks.append(block)
        cur_tokens += block_tokens

    flush_chunk()
    return chunks
