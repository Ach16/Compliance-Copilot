"""Action Plans — Corrective Actions & Policy Amendment Drafts."""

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
    divider, notice, empty_state,
)
from app.components.sidebar import render_sidebar
from core import get_application_status, get_llm_health_status, initialize_application
from core.action_generation_pipeline import (
    ActionGenerationSummary,
    get_document_action_view_data,
    run_action_generation,
)
from core.obligation_extractor import list_documents_with_clause_counts
from database.schemas import ActionGenerationStatus, FindingStatus, ReviewPriorityLevel, SeverityLevel
from utils.exceptions import CopilotError


def main() -> None:
    st.set_page_config(page_title="Action Plans | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Action Plans",
        "AI-generated corrective action plans and policy amendment drafts — pending compliance officer approval",
    )

    notice(
        "All outputs on this page are <strong>AI-generated recommendations — NOT APPROVED</strong>. "
        "No action is effective until reviewed and approved on the Review & Approvals page.",
        kind="warn",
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
        key="action_doc_select",
    )
    include_hist = st.checkbox("Include historical versions", value=False)
    view_data = get_document_action_view_data(selected_doc_id, include_historical=include_hist)

    findings = view_data["findings"]
    actions = view_data["actions"]
    amendments = view_data["amendments"]
    findings_by_id = view_data["findings_by_id"]
    obl_map = view_data["obligations"]
    policy_map = view_data["policies"]

    # ── Overview metrics ──────────────────────────────────────────────
    section_title("Overview")

    eligible_cnt = sum(
        1 for f in findings
        if f.status in {FindingStatus.NON_COMPLIANT, FindingStatus.PARTIAL, FindingStatus.NO_POLICY} and not f.ambiguity_flag
    )
    findings_with_plans = len({a.finding_id for a in actions if a.generation_status == ActionGenerationStatus.DRAFT})
    draft_actions = sum(1 for a in actions if a.generation_status == ActionGenerationStatus.DRAFT)
    manual_cnt = sum(1 for a in actions if a.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED)
    failed_cnt = sum(1 for a in actions if a.generation_status == ActionGenerationStatus.GENERATION_FAILED)

    kpi_cols = st.columns(6)
    kpi_cols[0].metric("Eligible Findings", eligible_cnt)
    kpi_cols[1].metric("Findings with Plans", findings_with_plans)
    kpi_cols[2].metric("Draft Corrective Actions", draft_actions)
    kpi_cols[3].metric("Policy Amendment Drafts", len(amendments))
    kpi_cols[4].metric("Deferred (Manual Review)", manual_cnt)
    kpi_cols[5].metric("Generation Failures", failed_cnt)

    # ── Generate controls ─────────────────────────────────────────────
    divider()
    section_title("Generate Action Plans")

    if not findings:
        notice("No gap analysis findings found for this document. Run Gap Analysis first.", kind="warn")
        return

    fc1, fc2, fc3 = st.columns(3)
    with fc1:
        sev_filter = st.multiselect("Filter Severity", [s.value for s in SeverityLevel], default=[])
    with fc2:
        prio_filter = st.multiselect("Filter Priority", [p.value for p in ReviewPriorityLevel], default=[])
    with fc3:
        status_filter_act = st.multiselect("Filter Finding Status", [s.value for s in FindingStatus], default=[])

    filtered_findings = [
        f for f in findings
        if (not sev_filter or f.severity.value in sev_filter)
        and (not prio_filter or f.review_priority_level.value in prio_filter)
        and (not status_filter_act or f.status.value in status_filter_act)
    ]

    if filtered_findings:
        labels = {
            f.id: (
                f"[{f.status.value} · {f.severity.value} · {f.review_priority_level.value}] "
                f"{(obl_map[f.obligation_id].requirement[:75] if f.obligation_id in obl_map else f.id)}"
            )
            for f in filtered_findings
        }
        selected_fids = st.multiselect(
            "Select findings (leave empty to process all filtered)",
            options=[f.id for f in filtered_findings],
            format_func=lambda fid: labels[fid],
        )

        gc1, gc2, gc3, gc4 = st.columns([1.4, 1.4, 1.2, 1.3])
        with gc1:
            repo_complete = st.checkbox("Policy repository completeness established", value=False)
        with gc2:
            force_regen = st.checkbox("Force regenerate existing drafts", value=False)
        with gc3:
            draft_amendments_chk = st.checkbox("Draft policy amendments", value=True)
        with gc4:
            llm_health = get_llm_health_status()
            has_actionable = any(f.status in {FindingStatus.NON_COMPLIANT, FindingStatus.PARTIAL, FindingStatus.NO_POLICY} for f in filtered_findings)
            can_run = llm_health.available or not has_actionable
            gen_btn = st.button("Generate Action Plans", type="primary", disabled=not can_run)

        if not llm_health.available:
            notice("Analysis engine is offline. Automated action plan drafting is currently unavailable.", kind="warn")

        if gen_btn:
            target_ids = selected_fids or [f.id for f in filtered_findings]
            with st.spinner("Generating draft corrective actions and policy amendments…"):
                try:
                    summary = run_action_generation(
                        finding_ids=target_ids,
                        document_id=selected_doc_id,
                        force_regenerate=force_regen,
                        repository_complete=repo_complete,
                        generate_amendments=draft_amendments_chk,
                        reference_date=date.today(),
                    )
                    st.session_state["last_action_gen_summary"] = summary.model_dump()
                    st.rerun()
                except CopilotError as exc:
                    notice(f"Action generation failed: {exc}", kind="error")
                except Exception as exc:
                    notice(f"Unexpected error: {exc}", kind="error")

        last_raw = st.session_state.get("last_action_gen_summary")
        if last_raw and last_raw.get("document_id") == selected_doc_id:
            last_sum = ActionGenerationSummary.model_validate(last_raw)
            notice(
                f"Status: <strong>{last_sum.status.value}</strong> | Processed: {last_sum.findings_processed} | "
                f"Actions: {last_sum.actions_created} | Amendments: {last_sum.amendments_created} | "
                f"Manual deferred: {last_sum.manual_review_deferred_count}",
                kind="success",
            )

    # ── Corrective actions table ───────────────────────────────────────
    divider()
    section_title("Draft Corrective Actions")

    draft_or_all = [a for a in actions if a.generation_status != ActionGenerationStatus.MANUAL_REVIEW_REQUIRED]
    if draft_or_all:
        rows = []
        for a in draft_or_all:
            f_obj = findings_by_id.get(a.finding_id)
            obl = obl_map.get(f_obj.obligation_id) if f_obj else None
            rows.append({
                "Title": (a.action_title or a.action_description)[:60],
                "Remediation Type": a.remediation_type.value if a.remediation_type else "—",
                "Department": a.department or "—",
                "Owner Role": a.owner_role or "—",
                "Priority": a.priority or "—",
                "Suggested Due": a.suggested_due_date or "—",
                "Review State": a.review_state.value,
                "Status": a.generation_status.value,
                "Obligation": obl.requirement[:60] + "…" if obl and len(obl.requirement) > 60 else (obl.requirement if obl else "—"),
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        a_by_id = {a.id: a for a in draft_or_all}
        selected_aid = st.selectbox(
            "Inspect Action Draft",
            options=[a.id for a in draft_or_all],
            format_func=lambda aid: f"[{a_by_id[aid].review_state.value}] {a_by_id[aid].action_title or aid}",
        )
        act = a_by_id[selected_aid]
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(
                '<div style="background:#FFFBEB;border:1px solid #FDE68A;border-radius:10px;'
                'padding:1rem 1.25rem;font-size:0.8rem;color:#92400E;margin-bottom:0.5rem;">'
                'AI-GENERATED DRAFT — NOT APPROVED</div>',
                unsafe_allow_html=True,
            )
            st.markdown(f"**Title:** {act.action_title or '—'}")
            st.markdown(f"**Recommendation:** {act.action_description}")
            st.markdown(f"**Reason:** {act.action_reason or '—'}")
            st.markdown(f"**Verification Criteria:** {act.verification_criteria or '—'}")
            st.markdown("**Dependencies:** " + (", ".join(act.dependencies) or "None"))
        with c2:
            st.markdown(f"**Department:** `{act.department or '—'}`")
            st.markdown(f"**Owner Role:** `{act.owner_role or '—'}`")
            st.markdown(f"**Priority:** `{act.priority or '—'}`")
            st.markdown(f"**Regulatory Deadline:** `{act.regulatory_deadline or 'None'}`")
            st.markdown(f"**Suggested Due Date:** `{act.suggested_due_date or 'None'}`")
            st.markdown(f"**Due-Date Basis:** {act.due_date_basis or '—'}")
    else:
        empty_state("✦", "No draft actions generated yet", "Run action generation above.")

    # ── Policy amendments ─────────────────────────────────────────────
    divider()
    section_title("Policy Amendment Drafts")

    draft_amendments = [
        am for am in amendments
        if am.amendment_type.value not in {"MANUAL_REVIEW_REQUIRED", "NO_AMENDMENT_REQUIRED"}
    ]
    if draft_amendments:
        am_by_id = {am.id: am for am in draft_amendments}
        selected_amid = st.selectbox(
            "Select Policy Amendment Draft",
            options=[am.id for am in draft_amendments],
            format_func=lambda amid: f"[{am_by_id[amid].amendment_type.value}] {am_by_id[amid].amendment_title}",
        )
        am = am_by_id[selected_amid]
        pol = policy_map.get(am.target_policy_id) if am.target_policy_id else None

        st.markdown(
            '<div style="background:#FFFBEB;border:1px solid #FDE68A;border-radius:10px;'
            'padding:0.75rem 1rem;font-size:0.8rem;color:#92400E;margin-bottom:0.75rem;">'
            'AI-GENERATED DRAFT — NOT APPROVED. Existing source policy files remain untouched.</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f"**Target Policy:** {(pol.title or pol.source) if pol else 'New Policy Provision'} | "
            f"**Section:** `{am.target_section or 'N/A'}` | **Type:** `{am.amendment_type.value}`"
        )

        col_ex, col_prop = st.columns(2)
        with col_ex:
            st.text_area("Existing Policy Wording", value=am.existing_wording or "(None — new provision)", height=140, disabled=True, key="am_existing")
        with col_prop:
            st.text_area("Proposed Wording (Draft)", value=am.proposed_wording or "", height=140, disabled=True, key="am_proposed")

        st.markdown(f"**Rationale:** {am.amendment_rationale}")
        if am.review_notes:
            notice(f"Review note: {am.review_notes}", kind="warn")
    else:
        empty_state("⬡", "No policy amendment drafts yet", "Run action generation and ensure 'Draft policy amendments' is checked.")

    # ── Deferred items ────────────────────────────────────────────────
    deferred = [a for a in actions if a.generation_status == ActionGenerationStatus.MANUAL_REVIEW_REQUIRED]
    if deferred:
        divider()
        section_title("Deferred — Manual Review Required")
        for da in deferred:
            notice(f"Finding <code>{da.finding_id[:8]}</code>: {da.manual_review_reason or da.action_description}", kind="warn")


if __name__ == "__main__":
    main()
