"""Policy Mapping — Internal Policy Repository & Obligation Coverage."""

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
from core.obligation_extractor import get_document_obligations_and_clauses, list_documents_with_clause_counts
from core.policy_ingest import PolicyIngestionStatus, ingest_control_entry, ingest_policy_document, list_policy_records
from core.policy_mapping_pipeline import (
    PolicyMappingSummary,
    get_document_mapping_view_data,
    get_policy_index_consistency,
    reindex_active_policies,
    run_policy_mapping,
)
from database.schemas import CoverageStatus, EvidenceVerificationStatus, PolicySourceType
from utils.exceptions import CopilotError


_POLICY_TYPE_OPTIONS = [t.value for t in PolicySourceType]


def _render_policy_repository() -> None:
    section_title("Internal Policy & Control Repository")

    tab_upload, tab_control, tab_inventory = st.tabs([
        "Upload Policy Document", "Add Control Entry", "Policy Inventory"
    ])

    with tab_upload:
        with st.form("policy_upload_form", clear_on_submit=False):
            uploaded_policy = st.file_uploader("Policy Document (PDF or TXT)", type=["pdf", "txt"])
            c1, c2 = st.columns(2)
            with c1:
                policy_title = st.text_input("Policy Title", placeholder="e.g., Information Security Policy")
                policy_type = st.selectbox("Policy Type", options=_POLICY_TYPE_OPTIONS)
                policy_category = st.text_input("Category (Optional)", placeholder="e.g., Information Security / KYC")
            with c2:
                department = st.text_input("Department (Optional)", placeholder="e.g., InfoSec")
                owner_role = st.text_input("Owner Role (Optional)", placeholder="e.g., CISO")
                effective_date = st.date_input("Effective Date (Optional)", value=None)
                last_reviewed = st.date_input("Last Reviewed (Optional)", value=None)
            upload_btn = st.form_submit_button("Ingest Policy Document", type="primary")

        if upload_btn:
            if uploaded_policy is None:
                notice("Please choose a PDF or TXT policy file.", kind="error")
            else:
                eff_title = policy_title.strip() or Path(uploaded_policy.name).stem
                try:
                    res = ingest_policy_document(
                        uploaded_policy.getvalue(),
                        file_name=uploaded_policy.name,
                        title=eff_title,
                        source_type=policy_type,
                        policy_category=policy_category.strip() or None,
                        department=department.strip() or None,
                        owner_role=owner_role.strip() or None,
                        effective_date=effective_date.isoformat() if effective_date else None,
                        last_reviewed_date=last_reviewed.isoformat() if last_reviewed else None,
                    )
                    if res.ingestion_status == PolicyIngestionStatus.SUCCESS:
                        notice(f"Ingested <strong>{res.policy_title}</strong> (v{res.version_number}, {res.total_chunks} chunks). Use Reindex to update coverage analysis.", kind="success")
                    elif res.ingestion_status == PolicyIngestionStatus.DUPLICATE:
                        notice(f"Duplicate policy file detected — reusing existing record v{res.version_number}.")
                    else:
                        notice(f"Policy ingestion failed: {res.error_message}", kind="error")
                except CopilotError as exc:
                    notice(f"Policy upload failed: {exc}", kind="error")

    with tab_control:
        with st.form("control_register_form", clear_on_submit=True):
            cc1, cc2 = st.columns(2)
            with cc1:
                ctrl_id = st.text_input("Control ID", placeholder="e.g., CTRL-SEC-01")
                ctrl_title = st.text_input("Control Title", placeholder="e.g., Annual Policy Board Review")
                ctrl_dept = st.text_input("Department (Optional)", placeholder="Information Security")
                ctrl_owner = st.text_input("Owner Role (Optional)", placeholder="CISO")
            with cc2:
                ctrl_freq = st.text_input("Control Frequency (Optional)", placeholder="Annual")
                ctrl_obj = st.text_input("Control Objective (Optional)")
                ctrl_evid = st.text_input("Evidence Requirements (Optional)")
            ctrl_desc = st.text_area("Control Description", placeholder="Describe the internal control operation…")
            add_ctrl_btn = st.form_submit_button("Add Control Entry", type="primary")

        if add_ctrl_btn:
            try:
                res = ingest_control_entry(
                    control_id=ctrl_id,
                    title=ctrl_title,
                    description=ctrl_desc,
                    control_objective=ctrl_obj.strip() or None,
                    department=ctrl_dept.strip() or None,
                    owner_role=ctrl_owner.strip() or None,
                    control_frequency=ctrl_freq.strip() or None,
                    evidence_requirements=ctrl_evid.strip() or None,
                )
                notice(f"Control <strong>{ctrl_id}</strong> saved (v{res.version_number}). Click Reindex to include it in coverage analysis.", kind="success")
            except CopilotError as exc:
                notice(f"Failed to save control entry: {exc}", kind="error")

    with tab_inventory:
        all_policies = list_policy_records(active_only=False)
        consistency = get_policy_index_consistency()

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Policy / Control Versions", len(all_policies))
        m2.metric("Active Chunks (DB)", consistency.sqlite_active_chunks)
        m3.metric("Indexed Chunks", consistency.indexed_chunks)
        m4.metric("Index Status", "Consistent" if consistency.is_consistent else "Needs Reindex")

        col_idx1, col_idx2 = st.columns([2, 3])
        with col_idx1:
            force_reindex = st.checkbox("Force Full Re-embed", value=False, key="force_reindex_chk")
        with col_idx2:
            if st.button("Reindex Active Policies", type="primary", key="reindex_btn"):
                with st.spinner("Updating policy coverage index…"):
                    try:
                        stats = reindex_active_policies(force=force_reindex)
                        notice(
                            f"Reindex complete: {stats['active_policies']} active policies, "
                            f"{stats['chunks_embedded']} chunks embedded, "
                            f"{stats['stale_chunks_removed']} stale chunks removed.",
                            kind="success",
                        )
                        st.rerun()
                    except CopilotError as exc:
                        notice(f"Reindexing failed: {exc}", kind="error")

        if all_policies:
            inv_rows = [
                {
                    "Title": p.title or p.source,
                    "Type": p.source_type.value,
                    "Version": f"v{p.version_number}",
                    "Active": "Yes" if p.is_active_version else "Historical",
                    "Control ID": p.control_id or "—",
                    "Department": p.department or "—",
                    "Owner Role": p.owner_role or "—",
                    "Status": p.status.value,
                }
                for p in all_policies
            ]
            st.dataframe(pd.DataFrame(inv_rows), use_container_width=True, hide_index=True)
        else:
            empty_state("⬡", "No policies or controls uploaded yet", "Use the Upload Policy Document tab above.")


def main() -> None:
    st.set_page_config(page_title="Policy Mapping | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Policy Mapping",
        "Map regulatory obligations to internal policies and controls, and assess coverage",
    )

    _render_policy_repository()
    divider()

    # ── Mapping controls ──────────────────────────────────────────────
    section_title("Run Policy Mapping")

    docs_with_counts = list_documents_with_clause_counts()
    if not docs_with_counts:
        notice("No regulatory documents ingested yet. Upload circulars on the Regulatory Documents page first.", kind="warn")
        return

    doc_labels = {
        doc.id: f"{doc.title} ({doc.authority.value} · {cnt} clauses)"
        for doc, cnt in docs_with_counts
    }
    doc_lookup = {doc.id: doc for doc, _ in docs_with_counts}
    selected_doc_id = st.selectbox(
        "Select Regulatory Document",
        options=list(doc_labels.keys()),
        format_func=lambda did: doc_labels[did],
        key="mapping_doc_select",
    )
    selected_doc = doc_lookup[selected_doc_id]
    obligations, _ = get_document_obligations_and_clauses(selected_doc_id)

    if not obligations:
        notice("No obligations found for this document. Run Obligation Analysis first.", kind="warn")
        return

    obl_labels = {
        o.id: f"[{o.obligation_type.value} · {o.citation_status.value}] {o.requirement[:85]}"
        for o in obligations
    }
    selected_obl_ids = st.multiselect(
        "Select specific obligations (leave empty to map all)",
        options=list(obl_labels.keys()),
        format_func=lambda oid: obl_labels[oid],
    )

    mc1, mc2, mc3 = st.columns(3)
    with mc1:
        top_k = st.slider("Top-K Policy Chunks", min_value=1, max_value=15, value=5)
    with mc2:
        force_remap = st.checkbox("Reprocess Existing Mappings", value=False)
    with mc3:
        llm_health = get_llm_health_status()
        run_map_btn = st.button("Run Policy Mapping", type="primary", disabled=not llm_health.available)

    if not llm_health.available:
        notice("Analysis engine is offline. Automated policy coverage evaluation is currently unavailable.", kind="warn")

    if run_map_btn:
        with st.spinner("Retrieving policy evidence and assessing coverage…"):
            try:
                summary = run_policy_mapping(
                    document_id=selected_doc_id,
                    obligation_ids=selected_obl_ids or None,
                    top_k=top_k,
                    force_reprocess=force_remap,
                )
                st.session_state["last_mapping_summary"] = summary.model_dump()
            except CopilotError as exc:
                notice(f"Policy mapping could not complete: {exc}", kind="error")
            except Exception as exc:
                notice(f"Unexpected error: {exc}", kind="error")

    last_sum_raw = st.session_state.get("last_mapping_summary")
    if last_sum_raw and last_sum_raw.get("document_id") == selected_doc_id:
        last_sum = PolicyMappingSummary.model_validate(last_sum_raw)
        notice(
            f"Status: <strong>{last_sum.status.value}</strong> | Processed: {last_sum.obligations_processed} | "
            f"Mappings created: {last_sum.total_mappings_created} | Skipped: {last_sum.obligations_skipped_existing}",
            kind="success",
        )
        if last_sum.failed_obligations:
            with st.expander(f"Failed obligations ({len(last_sum.failed_obligations)})", expanded=True):
                for fail in last_sum.failed_obligations:
                    st.error(f"{fail.obligation_id}: {fail.error}")

    view_data = get_document_mapping_view_data(selected_doc_id)
    mappings = view_data["mappings"]
    obl_map = view_data["obligations"]
    clause_map = view_data["clauses"]
    policy_map = view_data["policies"]

    divider()
    section_title("Coverage Summary")

    s_cols = st.columns(7)
    s_cols[0].metric("Total Mappings", len(mappings))
    s_cols[1].metric("Full Coverage", sum(1 for m in mappings if m.coverage_status == CoverageStatus.FULL_COVERAGE))
    s_cols[2].metric("Partial Coverage", sum(1 for m in mappings if m.coverage_status == CoverageStatus.PARTIAL_COVERAGE))
    s_cols[3].metric("No Coverage", sum(1 for m in mappings if m.coverage_status == CoverageStatus.NO_COVERAGE))
    s_cols[4].metric("Unclear", sum(1 for m in mappings if m.coverage_status == CoverageStatus.UNCLEAR))
    s_cols[5].metric("Not Applicable", sum(1 for m in mappings if m.coverage_status == CoverageStatus.NOT_APPLICABLE))
    s_cols[6].metric("Evidence Issues", sum(1 for m in mappings if m.evidence_verification_status != EvidenceVerificationStatus.EXACT_MATCH))

    if not mappings:
        empty_state("⬡", "No policy mappings recorded", "Run Policy Mapping above.")
        return

    divider()
    section_title("Mapping Results")

    f1, f2, f3, f4 = st.columns(4)
    with f1:
        cov_filter = st.multiselect("Coverage Status", sorted({m.coverage_status.value for m in mappings if m.coverage_status}), default=[])
    with f2:
        ptype_filter = st.multiselect("Policy Type", sorted({policy_map[m.policy_id].source_type.value for m in mappings if m.policy_id in policy_map}), default=[])
    with f3:
        dept_filter = st.multiselect("Department", sorted({policy_map[m.policy_id].department for m in mappings if m.policy_id in policy_map and policy_map[m.policy_id].department}), default=[])
    with f4:
        ev_filter = st.multiselect("Evidence Verification", sorted({m.evidence_verification_status.value for m in mappings}), default=[])

    filtered = []
    for m in mappings:
        pol = policy_map.get(m.policy_id)
        if cov_filter and (not m.coverage_status or m.coverage_status.value not in cov_filter):
            continue
        if ptype_filter and (not pol or pol.source_type.value not in ptype_filter):
            continue
        if dept_filter and (not pol or pol.department not in dept_filter):
            continue
        if ev_filter and m.evidence_verification_status.value not in ev_filter:
            continue
        filtered.append(m)

    if not filtered:
        notice("No mappings match the selected filters.", kind="warn")
        return

    rows = []
    for m in filtered:
        obl = obl_map.get(m.obligation_id)
        pol = policy_map.get(m.policy_id)
        rows.append({
            "Obligation": (obl.requirement[:80] + "…" if obl and len(obl.requirement) > 80 else (obl.requirement if obl else m.obligation_id)),
            "Obligation Type": obl.obligation_type.value if obl else "—",
            "Mapped Policy": (pol.title or pol.source) if pol else m.policy_id,
            "Policy Section": m.section_reference or "—",
            "Coverage Status": m.coverage_status.value if m.coverage_status else "—",
            "Evidence Verification": m.evidence_verification_status.value,
            "Department": pol.department if pol and pol.department else "—",
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    divider()
    section_title("Detailed Mapping View")

    m_by_id = {m.id: m for m in filtered}
    selected_mid = st.selectbox(
        "Select Mapping to Inspect",
        options=[m.id for m in filtered],
        format_func=lambda mid: (
            f"[{m_by_id[mid].coverage_status.value if m_by_id[mid].coverage_status else '—'} | "
            f"{m_by_id[mid].evidence_verification_status.value}] "
            f"{(obl_map[m_by_id[mid].obligation_id].requirement[:65] if m_by_id[mid].obligation_id in obl_map else mid)}"
        ),
    )
    m = m_by_id[selected_mid]
    obl = obl_map.get(m.obligation_id)
    clause = clause_map.get(obl.clause_id) if obl else None
    pol = policy_map.get(m.policy_id)

    if m.evidence_verification_status != EvidenceVerificationStatus.EXACT_MATCH:
        notice(
            f"Evidence verification status is <strong>{m.evidence_verification_status.value}</strong>. "
            "Human review is required before relying on this mapping for compliance determination.",
            kind="warn",
        )

    col_reg, col_pol = st.columns(2)
    with col_reg:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Regulatory Source</div>',
            unsafe_allow_html=True,
        )
        st.markdown(f"**Document:** {selected_doc.title} (`{selected_doc.authority.value}`)")
        clause_num = clause.clause_number if clause and clause.clause_number else "Unnumbered"
        st.markdown(f"**Clause:** `{clause_num}` | **Page:** `{obl.source_page_number if obl else '—'}`")
        if obl:
            st.markdown(f"**Requirement:** {obl.requirement}")
            st.text_area("Source Quotation", value=obl.source_quote, height=130, disabled=True, key="reg_quote_detail")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_pol:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Internal Policy Evidence</div>',
            unsafe_allow_html=True,
        )
        pol_title = (pol.title or pol.source) if pol else m.policy_id
        st.markdown(f"**Policy:** {pol_title} (v{m.policy_version})")
        st.markdown(f"**Section:** `{m.section_reference or 'N/A'}` | **Verification:** `{m.evidence_verification_status.value}`")
        st.text_area("Policy Quotation", value=m.evidence_quote or "No supporting quotation cited.", height=130, disabled=True, key="pol_quote_detail")
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(f"**Coverage Assessment:** `{m.coverage_status.value if m.coverage_status else 'N/A'}`")
    st.markdown(f"**Explanation:** {m.mapping_reason or 'No explanation provided.'}")

    c_cov, c_uncov = st.columns(2)
    with c_cov:
        st.markdown("**Covered Components**")
        for item in (m.covered_components or []):
            st.markdown(f"- {item}")
        if not m.covered_components:
            st.caption("None identified.")
    with c_uncov:
        st.markdown("**Uncovered Components**")
        for item in (m.uncovered_components or []):
            st.markdown(f"- {item}")
        if not m.uncovered_components:
            st.caption("None identified.")


if __name__ == "__main__":
    main()
