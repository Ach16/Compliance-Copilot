"""Obligations — Obligation Analysis and Citation Verification."""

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
from core import get_application_status, get_llm_health_status, initialize_application
from core.obligation_extractor import (
    ObligationExtractionSummary,
    extract_obligations,
    get_document_obligations_and_clauses,
    list_documents_with_clause_counts,
)
from database.schemas import CitationStatus, DeadlineType, ObligationRecord, ObligationType, PipelineRunStatus
from utils.exceptions import CopilotError


def _render_summary_metrics(clauses_processed: int, obligations: list[ObligationRecord]) -> None:
    mandatory = sum(1 for o in obligations if o.obligation_type == ObligationType.MANDATORY)
    advisory = sum(1 for o in obligations if o.obligation_type == ObligationType.ADVISORY)
    prohibition = sum(1 for o in obligations if o.obligation_type == ObligationType.PROHIBITION)
    conditional = sum(1 for o in obligations if o.obligation_type == ObligationType.CONDITIONAL)
    exact = sum(1 for o in obligations if o.citation_status == CitationStatus.EXACT_MATCH)
    probable = sum(1 for o in obligations if o.citation_status == CitationStatus.PROBABLE_MATCH)
    unverified = sum(1 for o in obligations if o.citation_status in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION})
    ambiguous = sum(1 for o in obligations if o.ambiguity_flag)

    r1 = st.columns(5)
    r1[0].metric("Clauses Processed", clauses_processed)
    r1[1].metric("Obligations Identified", len(obligations))
    r1[2].metric("Mandatory", mandatory)
    r1[3].metric("Advisory", advisory)
    r1[4].metric("Prohibition / Conditional", f"{prohibition} / {conditional}")

    r2 = st.columns(4)
    r2[0].metric("Exact Citations", exact)
    r2[1].metric("Probable Citations", probable)
    r2[2].metric("Unverified / Missing", unverified)
    r2[3].metric("Ambiguous Flags", ambiguous)


def _render_last_run(summary: ObligationExtractionSummary) -> None:
    if summary.status == PipelineRunStatus.COMPLETED:
        notice(
            f"Obligation analysis completed: <strong>{summary.obligations_extracted}</strong> obligation(s) identified "
            f"across <strong>{summary.clauses_processed}</strong> clause(s).",
            kind="success",
        )
    elif summary.status == PipelineRunStatus.PARTIALLY_COMPLETED:
        notice(
            f"Partial completion: {summary.obligations_extracted} obligation(s) extracted. "
            f"{summary.failed_batches}/{summary.total_batches} batch(es) failed.",
            kind="warn",
        )
    else:
        notice(f"Analysis failed across all {summary.total_batches} batch(es).", kind="error")

    if summary.obligations_skipped_idempotent > 0:
        notice(f"Skipped {summary.obligations_skipped_idempotent} already-extracted obligation(s).")
    if summary.batch_errors:
        with st.expander(f"Processing Errors ({len(summary.batch_errors)})", expanded=True):
            for err in summary.batch_errors:
                st.error(f"Batch {err.batch_index}: {err.error}")


def main() -> None:
    st.set_page_config(page_title="Obligations | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Obligation Analysis",
        "Extract structured regulatory obligations and verify source citations",
    )

    docs_with_counts = list_documents_with_clause_counts()
    if not docs_with_counts:
        empty_state("▤", "No regulatory documents found", "Upload a regulatory circular on the Regulatory Documents page first.")
        return

    doc_labels = {
        doc.id: f"{doc.title} ({doc.authority.value} · {clause_count} clauses)"
        for doc, clause_count in docs_with_counts
    }
    doc_lookup = {doc.id: (doc, cnt) for doc, cnt in docs_with_counts}

    selected_doc_id = st.selectbox(
        "Select Regulatory Document",
        options=list(doc_labels.keys()),
        format_func=lambda did: doc_labels[did],
    )
    selected_doc, clause_count = doc_lookup[selected_doc_id]

    info_cols = st.columns(4)
    info_cols[0].metric("Regulator", selected_doc.authority.value)
    info_cols[1].metric("Reference", selected_doc.reference_number or "—")
    info_cols[2].metric("Extracted Clauses", clause_count)
    info_cols[3].metric("Document Status", selected_doc.status.value)

    divider()
    section_title("Run Obligation Analysis")

    llm_health = get_llm_health_status()
    if not llm_health.available:
        notice(
            "Obligation analysis is currently unavailable because the analysis engine is offline. "
            "Contact your system administrator or check environment configuration.",
            kind="warn",
        )

    ctrl1, ctrl2 = st.columns([2, 3])
    with ctrl1:
        force_reprocess = st.checkbox("Re-extract (replace existing obligations for this document)", value=False)
    with ctrl2:
        run_clicked = st.button(
            "Run Obligation Analysis",
            type="primary",
            disabled=(clause_count == 0 or not llm_health.available),
        )

    if run_clicked:
        with st.spinner("Extracting obligations and verifying citations…"):
            try:
                summary = extract_obligations(selected_doc.id, force_reprocess=force_reprocess)
                st.session_state["last_obligation_run"] = summary.model_dump()
            except CopilotError as exc:
                notice(f"Obligation extraction could not complete: {exc}", kind="error")
            except Exception as exc:
                notice(f"Unexpected error: {exc}", kind="error")

    last_run_data = st.session_state.get("last_obligation_run")
    if last_run_data and last_run_data.get("document_id") == selected_doc.id:
        _render_last_run(ObligationExtractionSummary.model_validate(last_run_data))

    obligations, clauses_by_id = get_document_obligations_and_clauses(selected_doc.id)

    divider()
    section_title("Summary")
    _render_summary_metrics(clauses_processed=clause_count, obligations=obligations)

    if not obligations:
        st.markdown("<div style='margin-top:1rem;'></div>", unsafe_allow_html=True)
        empty_state("≡", "No obligations extracted yet", "Click Run Obligation Analysis above to extract and verify obligations.")
        return

    divider()
    section_title("Obligations")

    f1, f2, f3, f4 = st.columns(4)
    with f1:
        selected_types = st.multiselect("Obligation Type", options=[t.value for t in ObligationType], default=[])
    with f2:
        selected_citations = st.multiselect("Citation Status", options=[c.value for c in CitationStatus], default=[])
    with f3:
        ambiguity_filter = st.selectbox("Ambiguity", options=["All", "Ambiguous Only", "Clear Only"])
    with f4:
        selected_deadlines = st.multiselect("Deadline Type", options=[d.value for d in DeadlineType], default=[])

    filtered = obligations
    if selected_types:
        filtered = [o for o in filtered if o.obligation_type.value in selected_types]
    if selected_citations:
        filtered = [o for o in filtered if o.citation_status.value in selected_citations]
    if ambiguity_filter == "Ambiguous Only":
        filtered = [o for o in filtered if o.ambiguity_flag]
    elif ambiguity_filter == "Clear Only":
        filtered = [o for o in filtered if not o.ambiguity_flag]
    if selected_deadlines:
        filtered = [o for o in filtered if o.deadline_type.value in selected_deadlines]

    if not filtered:
        notice("No obligations match the current filter selection.", kind="warn")
        return

    table_rows = []
    for o in filtered:
        src_clause = clauses_by_id.get(o.clause_id)
        table_rows.append({
            "Requirement": o.requirement[:100] + "…" if len(o.requirement) > 100 else o.requirement,
            "Type": o.obligation_type.value,
            "Applicable Entity": o.applicable_entity or "Unspecified",
            "Deadline": o.deadline_text or o.deadline_date or o.deadline_type.value,
            "Responsible Function": o.responsible_function or "Unspecified",
            "Citation Status": o.citation_status.value,
            "Source Clause": (src_clause.clause_number if src_clause else None) or "Unnumbered",
            "Page": o.source_page_number or (src_clause.page_number if src_clause else None) or "—",
        })
    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    divider()
    section_title("Obligation Detail & Source Evidence")

    obligation_by_id = {o.id: o for o in filtered}
    selected_obl_id = st.selectbox(
        "Select Obligation to Inspect",
        options=[o.id for o in filtered],
        format_func=lambda oid: (
            f"[{obligation_by_id[oid].obligation_type.value} | {obligation_by_id[oid].citation_status.value}] "
            f"{obligation_by_id[oid].requirement[:90]}"
        ),
    )
    obl = obligation_by_id[selected_obl_id]
    src_clause = clauses_by_id.get(obl.clause_id)

    if obl.citation_status == CitationStatus.PROBABLE_MATCH:
        notice("Probable Match: Fuzzy matching found the source, but exact verification failed. Manual review of the exact wording is required before relying on this citation.", kind="warn")
    elif obl.citation_status in {CitationStatus.UNVERIFIED, CitationStatus.MISSING_CITATION}:
        notice(f"{obl.citation_status.value}: This quotation could not be reliably verified against stored regulatory text. Do not treat it as verified regulatory evidence.", kind="error")

    if obl.duplicate_flag:
        notice(f"Flagged as potentially overlapping with obligation <code>{obl.duplicate_of}</code> — preserved separately to retain distinct context.")

    col_obl, col_src = st.columns(2)
    with col_obl:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1.1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Obligation Interpretation</div>',
            unsafe_allow_html=True,
        )
        st.markdown(f"**Requirement:** {obl.requirement}")
        st.markdown(f"**Regulatory Action:** {obl.regulatory_action or 'Not specified'}")
        st.markdown(f"**Type:** `{obl.obligation_type.value}`")
        st.markdown(f"**Applicable Entity:** {obl.applicable_entity or 'Unspecified'} (`{obl.applicability_status.value}`)")
        if obl.applicability_conditions:
            st.markdown(f"**Conditions:** {obl.applicability_conditions}")
        st.markdown(f"**Deadline:** {obl.deadline_text or 'Not specified'} | **Date:** {obl.deadline_date or 'N/A'} | **Type:** `{obl.deadline_type.value}`")
        if obl.ambiguity_flag or obl.ambiguity_reason:
            notice(f"Ambiguity noted: {obl.ambiguity_reason or 'Flagged as ambiguous.'}", kind="warn")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_src:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1.1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Verified Regulatory Source</div>',
            unsafe_allow_html=True,
        )
        st.markdown(f"**Document:** {selected_doc.title}")
        clause_num = src_clause.clause_number if src_clause and src_clause.clause_number else "Unnumbered"
        st.markdown(f"**Clause:** `{clause_num}` | **Page:** `{obl.source_page_number or 'Unresolved'}`")
        score_str = f"{obl.citation_match_score * 100:.1f}%" if obl.citation_match_score is not None else "N/A"
        st.markdown(f"**Citation Status:** `{obl.citation_status.value}` | **Match Score:** `{score_str}`")
        st.text_area("Source Quotation", value=obl.source_quote, height=160, disabled=True)
        if src_clause:
            with st.expander("Full Clause Context"):
                st.text(src_clause.clause_text)
        st.markdown("</div>", unsafe_allow_html=True)


if __name__ == "__main__":
    main()
