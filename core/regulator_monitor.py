"""Live regulatory website & RSS feed monitoring for RBI and SEBI."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from config.settings import PROJECT_ROOT
from core.ingest import IngestionResult, ingest_regulatory_pdf
from database.repositories import documents as doc_repo
from utils.exceptions import DocumentProcessingError, ValidationError
from utils.logger import get_logger

logger = get_logger("core.regulator_monitor")

REGULATOR_FEEDS: dict[str, str] = {
    "RBI": "https://www.rbi.org.in/notifications_rss.xml",
    "SEBI": "https://www.sebi.gov.in/sebirss.xml",
}

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, text/html, application/pdf, */*",
}

_PDF_HREF_RE = re.compile(r'(?:href|src)\s*=\s*["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', re.IGNORECASE)


@dataclass(frozen=True)
class RegulatorUpdateItem:
    authority: str
    title: str
    link: str
    published_at: str
    already_ingested: bool
    matched_document_id: str | None = None


def _normalize_title(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


def fetch_regulator_updates(
    authority: str = "ALL",
    *,
    limit_per_source: int = 12,
    timeout_seconds: float = 12.0,
) -> dict[str, Any]:
    """Fetch latest live notifications from RBI and/or SEBI RSS feeds."""
    auth_upper = (authority or "ALL").strip().upper()
    if auth_upper == "ALL":
        targets = list(REGULATOR_FEEDS.items())
    elif auth_upper in REGULATOR_FEEDS:
        targets = [(auth_upper, REGULATOR_FEEDS[auth_upper])]
    else:
        raise ValidationError(f"Unsupported monitor authority '{authority}'. Choose ALL, RBI, or SEBI.")

    existing_docs = doc_repo.get_all_documents()
    existing_by_url = {
        (d.source_url or "").strip(): d.id
        for d in existing_docs
        if d.source_url and d.source_url.strip()
    }
    existing_by_title = {
        _normalize_title(d.title): d.id
        for d in existing_docs
        if d.title
    }

    items: list[dict[str, Any]] = []
    source_status: dict[str, str] = {}

    for auth, feed_url in targets:
        try:
            resp = httpx.get(
                feed_url,
                headers=_DEFAULT_HEADERS,
                timeout=timeout_seconds,
                follow_redirects=True,
            )
            resp.raise_for_status()
            xml_text = resp.text.lstrip("\ufeff").strip()
            root = ET.fromstring(xml_text)
            channel_items = root.findall("./channel/item")[:limit_per_source]
            for node in channel_items:
                title = (node.findtext("title") or "").strip()
                link = (node.findtext("link") or "").strip()
                pub_date = (node.findtext("pubDate") or "").strip()
                if not title or not link:
                    continue
                matched_id = existing_by_url.get(link) or existing_by_title.get(_normalize_title(title))
                items.append(
                    asdict(
                        RegulatorUpdateItem(
                            authority=auth,
                            title=title,
                            link=link,
                            published_at=pub_date,
                            already_ingested=matched_id is not None,
                            matched_document_id=matched_id,
                        )
                    )
                )
            source_status[auth] = f"OK ({len(channel_items)} fetched)"
        except Exception as exc:
            logger.warning("Failed to fetch %s feed (%s): %s", auth, feed_url, exc)
            source_status[auth] = f"Unavailable ({exc.__class__.__name__})"

    return {
        "authority": auth_upper,
        "total_items": len(items),
        "new_count": sum(1 for i in items if not i["already_ingested"]),
        "source_status": source_status,
        "items": items,
    }


def _unwrap_viewer_pdf_url(candidate_url: str) -> str:
    """Unwrap SEBI-style `/web/?file=https://...pdf` PDF.js viewer wrapper URLs."""
    parsed = urlparse(candidate_url)
    qs = parse_qs(parsed.query)
    if "file" in qs and qs["file"]:
        inner = qs["file"][0].strip()
        if inner.startswith(("http://", "https://")):
            return inner
    return candidate_url


def _resolve_pdf_url_from_page(
    client: httpx.Client,
    page_url: str,
) -> tuple[str, bytes | None]:
    """Return `(pdf_url, optional_already_fetched_bytes)` using an active HTTP cookie session."""
    clean_url = _unwrap_viewer_pdf_url(page_url)
    if clean_url.lower().split("?")[0].endswith(".pdf"):
        resp = client.get(clean_url, headers={"Referer": page_url})
        resp.raise_for_status()
        if resp.content.lstrip().startswith(b"%PDF-"):
            return str(resp.url), resp.content

    resp = client.get(page_url)
    resp.raise_for_status()
    if resp.content.lstrip().startswith(b"%PDF-"):
        return str(resp.url), resp.content

    matches = _PDF_HREF_RE.findall(resp.text)
    if not matches:
        raise DocumentProcessingError(
            "No downloadable PDF link was found on the regulator notification page."
        )
    # Prefer direct notification/circular/attachdocs PDFs over generic site footer PDFs
    preferred = [
        m for m in matches
        if any(
            tok in m.lower()
            for tok in ("notification/pdfs", "attachdocs", "circular", "notif", "file=")
        )
    ]
    ordered = preferred + [m for m in matches if m not in preferred]
    for raw_match in ordered:
        resolved = _unwrap_viewer_pdf_url(urljoin(str(resp.url), raw_match))
        pdf_resp = client.get(resolved, headers={"Referer": str(resp.url)})
        if pdf_resp.status_code == 200 and pdf_resp.content.lstrip().startswith(b"%PDF-"):
            return str(pdf_resp.url), pdf_resp.content

    raise DocumentProcessingError(
        "Found PDF link(s) on regulator page, but the server returned an HTML/bot-protection page instead of '%PDF-' content. "
        "Please open the circular link in your browser, save the PDF into regulatory_documents/<Authority>/, and click 'Bulk Ingest All Folder PDFs'."
    )


def _normalize_pub_date(raw_date: str | None) -> str | None:
    if not raw_date or not raw_date.strip():
        return None
    s = raw_date.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:
        pass
    cleaned = re.sub(r"[+-]\d{4}$", "", s).strip()
    for fmt in ("%d %b, %Y", "%d %b %Y", "%d %B, %Y", "%d %B %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def fetch_and_ingest_regulator_url(
    *,
    authority: str,
    title: str,
    url: str,
    published_at: str | None = None,
) -> IngestionResult:
    """Download the PDF for a live regulator circular URL and ingest it into VigilantAI."""
    if not url or not url.strip().startswith(("http://", "https://")):
        raise ValidationError("A valid http(s) regulator URL is required.")

    auth_clean = authority.strip()
    if auth_clean not in {"RBI", "SEBI", "IRDAI", "MeitY", "Other"}:
        auth_clean = "Other"

    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", title.strip())[:70].strip("_") or "regulator_circular"
    file_name = f"{safe_stem}.pdf"
    reg_folder = PROJECT_ROOT / "regulatory_documents" / auth_clean
    reg_folder.mkdir(parents=True, exist_ok=True)
    local_copy = reg_folder / file_name

    if local_copy.exists():
        existing_bytes = local_copy.read_bytes()
        if existing_bytes.lstrip().startswith(b"%PDF-"):
            pdf_bytes = existing_bytes
        else:
            pdf_bytes = b""
    else:
        pdf_bytes = b""

    if not pdf_bytes:
        try:
            with httpx.Client(headers=_DEFAULT_HEADERS, timeout=30.0, follow_redirects=True) as client:
                _, pdf_bytes = _resolve_pdf_url_from_page(client, url.strip())
            if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF-"):
                raise DocumentProcessingError("Downloaded file did not contain a valid '%PDF-' header.")
        except DocumentProcessingError:
            raise
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to download regulator PDF from {url}: {exc}") from exc

    res = ingest_regulatory_pdf(
        pdf_bytes,
        file_name=file_name,
        title=title.strip() or safe_stem,
        authority=auth_clean,
        publication_date=_normalize_pub_date(published_at),
        source_url=url.strip(),
    )

    # Drop a copy in regulatory_documents/<Authority>/ so folder stays in sync
    if not local_copy.exists():
        local_copy.write_bytes(pdf_bytes)

    return res
