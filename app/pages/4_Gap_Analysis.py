"""Gap Analysis — Compliance Findings & Severity Assessment."""

from __future__ import annotations

import sys
from datetime import date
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
from core.gap_analysis_pipeline import GapAnalysisSummary, get_document_gap_view_data, run_gap_analysis
from core.obligation_extractor import list_documents_with_clause_counts
from database.schemas import CitationStatus, EvidenceType, FindingStatus, ReviewPriorityLevel, SeverityLevel
from utils.exceptions import CopilotError


def _sev_color(sev: str) -> str:
    return {"CRITICAL": "red", "HIGH": "amber", "MEDIUM": "amber", "LOW": "green"}.get(sev.upper(), "")


def main() -> None:
    st.set_page_config(page_title="Gap Analysis | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Compliance Gap Analysis",
        "Identify gaps between regulatory obligations and internal policy coverage, with deterministic severity scoring",
    )

    docs_with_counts = list_documents_with_clause_counts()
    if not docs_with_counts:
        empty_state("▤", "No regulatory documents found", "Upload circulars on the Regulatory Documents page first.")
        return

    doc_labels = {
        doc.id: f"{doc.title} ({doc.authority.value} · {cnt} clauses)"
        for doc, cnt in docs_with_counts
    }
    selected_doc_id = st.selectbox(
        "Select Regulatory Document",
        options=list(doc_labels.keys()),
        format_func=lambda did: doc_labels[did],
        key="gap_doc_select",
    )
    include_hist = st.checkbox("Include historical finding versions", value=False)
    view_data = get_document_gap_view_data(selected_doc_id, include_historical=include_hist)

    # ── Run controls ─────────────────────────────────────────────────
    divider()
    section_title("Run Gap Analysis")

    obligations_map = view_data["obligations"]
    mappings_by_obl = view_data["mappings_by_obligation"]

    if not obligations_map:
        notice("No obligations extracted for this document. Run Obligation Analysis first.", kind="warn")
    else:
        obl_list = list(obligations_map.values())
        obl_labels = {
            o.id: f"[{o.obligation_type.value} · {len(mappings_by_obl.get(o.id, []))} mapping(s)] {o.requirement[:85]}"
            for o in obl_list
        }
        selected_obl_ids = st.multiselect(
            "Select specific obligations (leave empty to analyze all)",
            options=list(obl_labels.keys()),
            format_func=lambda oid: obl_labels[oid],
        )

        c1, c2, c3, c4 = st.columns([1.4, 1.4, 1.2, 1.2])
        with c1:
            repo_complete = st.checkbox(
                "Policy repository completeness established", value=False,
                help="When unchecked, obligations without matching internal policies are routed to Manual Check."
            )
        with c2:
            force_reprocess = st.checkbox("Reprocess existing findings", value=False)
        with c3:
            use_today_ref = st.checkbox("Evaluate due dates vs. today", value=True)
        with c4:
            llm_health = get_llm_health_status()
            has_mapped = any(mappings_by_obl.values())
            can_run = llm_health.available or not has_mapped
            run_btn = st.button("Run Gap Analysis", type="primary", disabled=not can_run)

        if not llm_health.available:
            notice(
                "Analysis engine is offline. Deterministic checks can still run for unverified citations; "
                "full semantic policy comparison requires an active analysis engine.",
                kind="warn",
            )

        if run_btn:
            with st.spinner("Analyzing compliance gaps…"):
                try:
                    summary = run_gap_analysis(
                        document_id=selected_doc_id,
                        obligation_ids=selected_obl_ids or None,
                        force_reprocess=force_reprocess,
                        repository_complete=repo_complete,
                        reference_date=date.today() if use_today_ref else None,
                    )
                    st.session_state["last_gap_summary"] = summary.model_dump()
                    st.rerun()
                except CopilotError as exc:
                    notice(f"Gap analysis could not complete: {exc}", kind="error")
                except Exception as exc:
                    notice(f"Unexpected error: {exc}", kind="error")

        last_raw = st.session_state.get("last_gap_summary")
        if last_raw and last_raw.get("document_id") == selected_doc_id:
            last_sum = GapAnalysisSummary.model_validate(last_raw)
            notice(
                f"Analysis complete — Status: <strong>{last_sum.status.value}</strong> | "
                f"Processed: {last_sum.obligations_processed} | "
                f"Findings created: {last_sum.total_findings_created} | "
                f"Skipped (current): {last_sum.obligations_skipped_existing}",
                kind="success",
            )
            if last_sum.failed_analyses:
                with st.expander(f"Failed analyses ({len(last_sum.failed_analyses)})", expanded=True):
                    for fail in last_sum.failed_analyses:
                        st.error(f"{fail.obligation_id}: {fail.error}")

    # ── Summary metrics ───────────────────────────────────────────────
    findings = view_data["findings"]
    if not findings:
        st.markdown("<div style='margin-top:1rem;'></div>", unsafe_allow_html=True)
        empty_state("△", "No findings yet", "Run Gap Analysis above to identify compliance gaps.")
        return

    divider()
    section_title("Summary")

    m_cols = st.columns(7)
    m_cols[0].metric("Total Findings", len(findings))
    m_cols[1].metric("Compliant", sum(1 for f in findings if f.status == FindingStatus.COMPLIANT))
    m_cols[2].metric("Partial", sum(1 for f in findings if f.status == FindingStatus.PARTIAL))
    m_cols[3].metric("Non-Compliant", sum(1 for f in findings if f.status == FindingStatus.NON_COMPLIANT))
    m_cols[4].metric("No Policy", sum(1 for f in findings if f.status == FindingStatus.NO_POLICY))
    m_cols[5].metric("Manual Check", sum(1 for f in findings if f.status == FindingStatus.MANUAL_CHECK))
    m_cols[6].metric("N/A", sum(1 for f in findings if f.status == FindingStatus.NOT_APPLICABLE))

    s_cols = st.columns(4)
    s_cols[0].metric("Critical", sum(1 for f in findings if f.severity == SeverityLevel.CRITICAL))
    s_cols[1].metric("High", sum(1 for f in findings if f.severity == SeverityLevel.HIGH))
    s_cols[2].metric("Medium", sum(1 for f in findings if f.severity == SeverityLevel.MEDIUM))
    s_cols[3].metric("Low", sum(1 for f in findings if f.severity == SeverityLevel.LOW))

    # ── Findings table ────────────────────────────────────────────────
    divider()
    section_title("Findings")

    obl_map = view_data["obligations"]
    clause_map = view_data["clauses"]
    mappings_by_obl = view_data["mappings_by_obligation"]
    policy_map = view_data["policies"]
    evidence_by_finding = view_data["evidence_by_finding"]
    doc = view_data["document"]

    f1, f2, f3, f4 = st.columns(4)
    with f1:
        status_filter = st.multiselect("Finding Status", [s.value for s in FindingStatus], default=[])
    with f2:
        sev_filter = st.multiselect("Severity", [s.value for s in SeverityLevel], default=[])
    with f3:
        prio_filter = st.multiselect("Review Priority", [p.value for p in ReviewPriorityLevel], default=[])
    with f4:
        obl_type_options = sorted({o.obligation_type.value for o in obl_map.values()})
        obl_type_filter = st.multiselect("Obligation Type", obl_type_options, default=[])

    filtered = []
    for f in findings:
        obl = obl_map.get(f.obligation_id)
        if status_filter and f.status.value not in status_filter:
            continue
        if sev_filter and f.severity.value not in sev_filter:
            continue
        if prio_filter and f.review_priority_level.value not in prio_filter:
            continue
        if obl_type_filter and (not obl or obl.obligation_type.value not in obl_type_filter):
            continue
        filtered.append(f)

    if not filtered:
        notice("No findings match the selected filters.", kind="warn")
        return

    table_rows = []
    for f in filtered:
        obl = obl_map.get(f.obligation_id)
        maps = mappings_by_obl.get(f.obligation_id, [])
        cov_summary = (
            ", ".join(sorted({m.coverage_status.value for m in maps if m.coverage_status})) or "No Mapping"
        )
        req_text = obl.requirement if obl else f.obligation_id
        table_rows.append({
            "Regulatory Requirement": req_text[:100] + "…" if len(req_text) > 100 else req_text,
            "Status": f.status.value,
            "Severity": f.severity.value,
            "Score": f.severity_score or 0,
            "Review Priority": f"{f.review_priority_level.value} (P{f.review_priority})",
            "Policy Coverage": cov_summary,
            "Responsible Function": (obl.responsible_function or "—") if obl else "—",
            "Review State": f.review_state.value,
        })
    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    # ── Finding detail ────────────────────────────────────────────────
    divider()
    section_title("Finding Detail & Traceability")

    f_by_id = {f.id: f for f in filtered}
    selected_fid = st.selectbox(
        "Select Finding to Inspect",
        options=[f.id for f in filtered],
        format_func=lambda fid: (
            f"[{f_by_id[fid].severity.value} · Score {f_by_id[fid].severity_score} · "
            f"{f_by_id[fid].review_priority_level.value} · {f_by_id[fid].status.value}] "
            f"{(obl_map[f_by_id[fid].obligation_id].requirement[:70] if f_by_id[fid].obligation_id in obl_map else fid)}"
        ),
    )

    f = f_by_id[selected_fid]
    obl = obl_map.get(f.obligation_id)
    clause = clause_map.get(obl.clause_id) if obl else None
    ev_list = evidence_by_finding.get(f.id, [])
    maps = mappings_by_obl.get(f.obligation_id, [])

    if f.ambiguity_flag or f.uncertainties or (obl and obl.citation_status != CitationStatus.EXACT_MATCH):
        notice(
            "This finding involves unverified evidence, applicability uncertainty, or ambiguity. "
            "Explicit compliance officer review is required before treating this as a confirmed gap.",
            kind="warn",
        )

    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1.1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Regulatory Source Evidence</div>',
            unsafe_allow_html=True,
        )
        if doc:
            st.markdown(f"**Document:** {doc.title} (`{doc.authority.value}`)")
        clause_num = clause.clause_number if clause and clause.clause_number else "Unnumbered"
        st.markdown(f"**Clause:** `{clause_num}` | **Page:** `{obl.source_page_number if obl else '—'}` | **Citation:** `{obl.citation_status.value if obl else '—'}`")
        if obl:
            st.markdown(f"**Requirement:** {obl.requirement}")
            st.text_area("Source Quotation", value=obl.source_quote, height=120, disabled=True, key="gap_reg_quote")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_right:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1.1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Internal Policy Evidence</div>',
            unsafe_allow_html=True,
        )
        if maps:
            mapped_names = [
                f"{(policy_map[m.policy_id].title or policy_map[m.policy_id].source) if m.policy_id in policy_map else m.policy_id} "
                f"(v{m.policy_version}, {m.evidence_verification_status.value})"
                for m in maps
            ]
            st.markdown("**Mapped Policies:** " + "; ".join(mapped_names))
        internal_ev = [
            e for e in ev_list
            if e.evidence_type in {EvidenceType.INTERNAL_POLICY, EvidenceType.INTERNAL_POLICY_RECORD, EvidenceType.INTERNAL_CONTROL}
        ]
        if internal_ev:
            for idx, ev in enumerate(internal_ev, start=1):
                st.caption(f"Evidence #{idx} · {ev.source_reference or ev.evidence_source} · Page {ev.page_number or '—'}")
                st.text_area(f"Policy Passage #{idx}", value=ev.evidence_text, height=85, disabled=True, key=f"gap_pol_ev_{idx}")
        else:
            notice("No internal policy evidence is linked to this finding.")
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown("**Gap Analysis**")
    st.markdown(f"**Summary:** {f.analysis_summary or '—'}")
    st.markdown(f"**Gap Description:** {f.gap_description or '—'}")

    if f.decomposed_components:
        comp_rows = [
            {
                "Component ID": c.get("component_id"),
                "Type": c.get("component_type"),
                "Requirement Component": c.get("requirement_text"),
                "Coverage": c.get("coverage_status"),
                "Gap / Reasoning": c.get("gap_description") or c.get("reasoning"),
            }
            for c in f.decomposed_components
        ]
        st.dataframe(pd.DataFrame(comp_rows), use_container_width=True, hide_index=True)

    cc1, cc2, cc3 = st.columns(3)
    with cc1:
        st.markdown("**Covered Components**")
        for item in f.covered_components:
            st.markdown(f"- {item}")
        if not f.covered_components:
            st.caption("None")
    with cc2:
        st.markdown("**Partial Requirements**")
        for item in f.partial_requirements:
            st.markdown(f"- {item}")
        if not f.partial_requirements:
            st.caption("None")
    with cc3:
        st.markdown("**Missing Requirements**")
        for item in f.missing_requirements:
            st.markdown(f"- {item}")
        if not f.missing_requirements:
            st.caption("None")

    divider()
    sc1, sc2, sc3 = st.columns(3)
    sc1.metric("Finding Status", f.status.value)
    sc2.metric("Severity", f"{f.severity.value} ({f.severity_score}/100)")
    sc3.metric("Review Priority", f"{f.review_priority_level.value} (P{f.review_priority})")
    st.markdown(f"**Severity Rationale:** {f.severity_rationale or f.rationale or '—'}")
    st.markdown(f"**Priority Rationale:** {f.priority_rationale or '—'}")


if __name__ == "__main__":
    main()
