"""Regulatory Documents — upload, ingestion, and clause inspection."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import streamlit as st

from app.components.design_system import (
    inject_global_css, page_header, section_title,
    divider, notice, empty_state, status_badge,
)
from app.components.sidebar import render_sidebar
from core import get_application_status, initialize_application
from core.ingest import (
    IngestionResult,
    IngestionStatus,
    ensure_ingestion_ready,
    get_document_clauses,
    ingest_regulatory_pdf,
    list_ingested_documents,
)
from utils.exceptions import CopilotError


AUTHORITY_OPTIONS = ["RBI", "SEBI", "IRDAI", "MeitY", "Other"]


def _status_color(status_val: str) -> str:
    return status_badge(status_val)


def _render_ingestion_result(result: IngestionResult, *, authority: str, uploaded_name: str) -> None:
    if result.ingestion_status == IngestionStatus.SUCCESS:
        notice(f"Document processed successfully: <strong>{result.document_title}</strong>", kind="success")
    elif result.ingestion_status == IngestionStatus.DUPLICATE:
        notice(f"Duplicate detected — reusing existing document record (hash prefix: <code>{result.file_hash[:12]}…</code>).")
    elif result.ingestion_status == IngestionStatus.OCR_REQUIRED:
        notice("This PDF appears to be scanned. Text-based PDFs are required; OCR is not supported in this release.", kind="warn")
    else:
        notice(f"Ingestion failed: {result.error_message or 'Unknown error'}", kind="error")

    cols = st.columns(4)
    cols[0].metric("Document", uploaded_name[:25] + "…" if len(uploaded_name) > 25 else uploaded_name)
    cols[1].metric("Authority", authority)
    cols[2].metric("Total Pages", result.total_pages)
    cols[3].metric("Extracted Clauses", result.total_clauses)

    if result.extraction_warnings:
        with st.expander(f"Extraction Warnings ({len(result.extraction_warnings)})", expanded=True):
            for w in result.extraction_warnings:
                st.warning(w)


def main() -> None:
    st.set_page_config(page_title="Regulatory Documents | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    settings = initialize_application()
    ensure_ingestion_ready()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Regulatory Documents",
        "Upload, ingest, and inspect regulatory circulars — RBI, SEBI, IRDAI, MeitY and others",
    )

    # ── Upload section ───────────────────────────────────────────────────
    section_title("Upload Regulatory Circular")

    with st.form("pdf_upload_form", clear_on_submit=False):
        st.markdown(
            '<div style="border:2px dashed #CBD5E1;border-radius:10px;padding:1rem;'
            'background:#F8FAFC;margin-bottom:1rem;">',
            unsafe_allow_html=True,
        )
        uploaded_file = st.file_uploader(
            f"Drop a PDF here (max {settings.max_upload_size_mb} MB, text-based only)",
            type=["pdf"],
        )
        st.markdown("</div>", unsafe_allow_html=True)

        c1, c2 = st.columns(2)
        with c1:
            authority = st.selectbox("Regulatory Authority", options=AUTHORITY_OPTIONS)
            title = st.text_input("Document Title", placeholder="e.g., Master Direction — Know Your Customer (KYC)")
            reference_number = st.text_input("Reference Number (Optional)", placeholder="e.g., RBI/DBR/2015-16/18")
        with c2:
            publication_date = st.date_input("Publication Date (Optional)", value=None)
            effective_date = st.date_input("Effective Date (Optional)", value=None)
            source_url = st.text_input("Source URL (Optional)", placeholder="https://…")

        submitted = st.form_submit_button("Upload & Process", type="primary")

    if submitted:
        if uploaded_file is None:
            notice("Please select a PDF file before submitting.", kind="error")
        else:
            effective_title = title.strip() or Path(uploaded_file.name).stem
            with st.spinner("Processing regulatory document…"):
                try:
                    result = ingest_regulatory_pdf(
                        uploaded_file.getvalue(),
                        file_name=uploaded_file.name,
                        title=effective_title,
                        authority=authority,
                        reference_number=reference_number.strip() or None,
                        publication_date=publication_date.isoformat() if publication_date else None,
                        effective_date=effective_date.isoformat() if effective_date else None,
                        source_url=source_url.strip() or None,
                    )
                    st.session_state["last_ingestion_result"] = result.model_dump()
                    st.session_state["last_ingestion_authority"] = authority
                    st.session_state["last_ingestion_filename"] = uploaded_file.name
                    if result.document_id:
                        st.session_state["selected_document_id"] = result.document_id
                except CopilotError as exc:
                    notice(f"Validation error: {exc}", kind="error")
                except Exception as exc:
                    notice(f"Unexpected error: {exc}", kind="error")

    if "last_ingestion_result" in st.session_state:
        divider()
        section_title("Ingestion Result")
        last_result = IngestionResult.model_validate(st.session_state["last_ingestion_result"])
        _render_ingestion_result(
            last_result,
            authority=st.session_state.get("last_ingestion_authority", "Other"),
            uploaded_name=st.session_state.get("last_ingestion_filename", last_result.document_title),
        )

    # ── Document inventory ────────────────────────────────────────────
    divider()
    section_title("Document Inventory")

    documents = list_ingested_documents()
    if not documents:
        empty_state("▤", "No documents ingested yet", "Upload a regulatory circular above to get started.")
        return

    # Summary metrics
    total = len(documents)
    authorities = {}
    for doc in documents:
        a = doc.authority.value
        authorities[a] = authorities.get(a, 0) + 1

    kpi_cols = st.columns(min(len(authorities) + 1, 6))
    kpi_cols[0].metric("Total Documents", total)
    for i, (auth, cnt) in enumerate(authorities.items(), 1):
        if i < len(kpi_cols):
            kpi_cols[i].metric(auth, cnt)

    divider()

    # Document table
    rows = []
    for doc in documents:
        rows.append({
            "Title": doc.title,
            "Regulator": doc.authority.value,
            "Reference": doc.reference_number or "—",
            "Published": str(doc.publication_date or "—"),
            "Effective": str(doc.effective_date or "—"),
            "Status": doc.status.value,
            "Version": f"v{doc.version_number}",
        })
    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)

    # ── Clause preview ────────────────────────────────────────────────
    divider()
    section_title("Clause Inspector")

    doc_labels = {
        doc.id: f"{doc.title} ({doc.authority.value})"
        for doc in documents
    }
    doc_ids = list(doc_labels.keys())
    default_doc_id = st.session_state.get("selected_document_id")
    default_index = doc_ids.index(default_doc_id) if default_doc_id in doc_ids else 0

    selected_doc_id = st.selectbox(
        "Select Document",
        options=doc_ids,
        index=default_index,
        format_func=lambda did: doc_labels[did],
    )
    selected_doc = next(d for d in documents if d.id == selected_doc_id)
    clauses = get_document_clauses(selected_doc.id)

    if not clauses:
        empty_state("≡", "No clauses extracted", f"No clauses stored for '{selected_doc.title}' (status: {selected_doc.status.value}).")
        return

    clause_by_id = {c.id: c for c in clauses}

    def _fmt_clause(cid: str) -> str:
        c = clause_by_id[cid]
        label = c.clause_number or f"¶{c.sequence_order + 1}"
        snippet = (c.normalized_text or c.clause_text)[:70].replace("\n", " ")
        page = f"p.{c.page_number}" + (f"–{c.end_page}" if c.end_page and c.end_page != c.page_number else "")
        return f"[{label}] ({page}) {snippet}"

    selected_clause_id = st.selectbox(
        "Select Clause",
        options=[c.id for c in clauses],
        format_func=_fmt_clause,
    )
    clause = clause_by_id[selected_clause_id]
    parent = clause_by_id.get(clause.parent_clause_id) if clause.parent_clause_id else None

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Clause Number", clause.clause_number or "Unnumbered")
    m2.metric("Start Page", clause.page_number)
    m3.metric("End Page", clause.end_page or clause.page_number)
    m4.metric("Parent Clause", (parent.clause_number or parent.id[:8]) if parent else "None")

    if parent:
        notice(f"Parent clause {parent.clause_number or 'Unnumbered'}: {(parent.normalized_text or parent.clause_text)[:200]}")

    tab_raw, tab_norm = st.tabs(["Raw Extracted Text", "Normalized Text"])
    with tab_raw:
        st.text_area("", value=clause.clause_text, height=220, disabled=True, label_visibility="collapsed")
    with tab_norm:
        st.text_area("", value=clause.normalized_text or clause.clause_text, height=220, disabled=True, label_visibility="collapsed")


if __name__ == "__main__":
    main()
