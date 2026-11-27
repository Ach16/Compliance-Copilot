"""Review & Approvals — Human-in-the-Loop Compliance Officer Governance."""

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
    divider, notice, empty_state,
)
from app.components.sidebar import render_sidebar
from core import get_application_status, initialize_application
from core.review_workflow import (
    get_demo_reviewer_identity,
    get_finding_limitation_reasons,
    get_review_dashboard_summary,
    submit_action_decision,
    submit_amendment_decision,
    submit_finding_decision,
)
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obligation_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionReviewState,
    AmendmentReviewState,
    ApprovedActionData,
    ApprovedAmendmentData,
    DueDateType,
    FindingStatus,
    PolicyAmendmentType,
    ReviewDecision,
    ReviewEntityType,
    ReviewState,
    SeverityLevel,
)
from utils.exceptions import CopilotError


def _render_reviewer_banner() -> None:
    reviewer = get_demo_reviewer_identity()
    notice(
        f"<strong>Active Reviewer:</strong> {reviewer.display_name} "
        f"(ID: <code>{reviewer.reviewer_id}</code>, Role: <code>{reviewer.role}</code>, Mode: <code>{reviewer.identity_mode}</code>). "
        "All decisions are immutably recorded in the audit log. Replace with SSO/RBAC before production deployment.",
    )


def _render_dashboard_metrics() -> None:
    summary = get_review_dashboard_summary()
    section_title("Review Queue Overview")

    col_f, col_a, col_p, col_audit = st.columns([2, 2, 2, 1])
    with col_f:
        st.markdown('<div style="font-size:0.75rem;font-weight:600;color:#64748B;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:0.5rem;">Compliance Findings</div>', unsafe_allow_html=True)
        f1, f2, f3 = st.columns(3)
        f1.metric("Pending / In Review",
                  summary.finding_counts.get(ReviewState.PENDING.value, 0) +
                  summary.finding_counts.get(ReviewState.IN_REVIEW.value, 0))
        f2.metric("Approved / Rejected",
                  summary.finding_counts.get(ReviewState.APPROVED.value, 0) +
                  summary.finding_counts.get(ReviewState.REJECTED.value, 0))
        f3.metric("Reanalysis Requested",
                  summary.finding_counts.get(ReviewState.REQUIRES_REANALYSIS.value, 0))

    with col_a:
        st.markdown('<div style="font-size:0.75rem;font-weight:600;color:#64748B;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:0.5rem;">Corrective Actions</div>', unsafe_allow_html=True)
        a1, a2, a3 = st.columns(3)
        a1.metric("Pending / In Review",
                  summary.action_counts.get(ActionReviewState.PENDING_REVIEW.value, 0) +
                  summary.action_counts.get(ActionReviewState.IN_REVIEW.value, 0))
        a2.metric("Approved", summary.action_counts.get(ActionReviewState.APPROVED.value, 0))
        a3.metric("Revision / Rejected",
                  summary.action_counts.get(ActionReviewState.REVISION_REQUESTED.value, 0) +
                  summary.action_counts.get(ActionReviewState.REJECTED.value, 0))

    with col_p:
        st.markdown('<div style="font-size:0.75rem;font-weight:600;color:#64748B;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:0.5rem;">Policy Amendment Drafts</div>', unsafe_allow_html=True)
        p1, p2, p3 = st.columns(3)
        p1.metric("Pending / In Review",
                  summary.amendment_counts.get(AmendmentReviewState.PENDING_REVIEW.value, 0) +
                  summary.amendment_counts.get(AmendmentReviewState.IN_REVIEW.value, 0))
        p2.metric("Approved", summary.amendment_counts.get(AmendmentReviewState.APPROVED.value, 0))
        p3.metric("Revision / Rejected",
                  summary.amendment_counts.get(AmendmentReviewState.REVISION_REQUESTED.value, 0) +
                  summary.amendment_counts.get(AmendmentReviewState.REJECTED.value, 0))

    with col_audit:
        st.markdown('<div style="font-size:0.75rem;font-weight:600;color:#64748B;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:0.5rem;">Audit Log</div>', unsafe_allow_html=True)
        st.metric("Total Events", summary.total_audit_events)


def _render_findings_tab() -> None:
    section_title("Findings Review Queue")

    docs = doc_repo.get_all_documents()
    doc_titles = {"All": None}
    for doc in docs:
        doc_titles[f"{doc.title} ({doc.authority.value})"] = doc.id

    all_findings = [f for f in finding_repo.get_findings() if f.is_current]

    fcol1, fcol2, fcol3, fcol4 = st.columns(4)
    selected_doc_label = fcol1.selectbox("Document", list(doc_titles.keys()), key="rev_finding_doc")
    selected_state = fcol2.selectbox("Review State", ["All"] + [s.value for s in ReviewState], key="rev_finding_state")
    selected_sev = fcol3.selectbox("Severity", ["All"] + [s.value for s in SeverityLevel], key="rev_finding_sev")
    selected_status = fcol4.selectbox("Gap Status", ["All"] + [s.value for s in FindingStatus], key="rev_finding_status")

    filtered = list(all_findings)
    if doc_titles[selected_doc_label] is not None:
        doc_findings = {f.id for f in finding_repo.get_findings_by_document(doc_titles[selected_doc_label], current_only=True)}
        filtered = [f for f in filtered if f.id in doc_findings]
    if selected_state != "All":
        filtered = [f for f in filtered if f.review_state.value == selected_state]
    if selected_sev != "All":
        filtered = [f for f in filtered if f.severity.value == selected_sev]
    if selected_status != "All":
        filtered = [f for f in filtered if f.status.value == selected_status]

    filtered.sort(key=lambda f: (f.review_priority, f.severity_score or 0, f.updated_at), reverse=True)

    if not filtered:
        empty_state("△", "No findings match the selected filters")
        return

    queue_rows = [
        {
            "Finding ID": f.id[:8],
            "Gap Status": f.status.value,
            "Severity": f.severity.value,
            "Score": f.severity_score,
            "Priority": f.review_priority,
            "Review State": f.review_state.value,
            "Version": f.review_version,
            "Summary": (f.analysis_summary or f.gap_description or "")[:90],
        }
        for f in filtered
    ]
    st.dataframe(pd.DataFrame(queue_rows), use_container_width=True, hide_index=True)

    finding_labels = {
        f"[{f.review_state.value}] {f.severity.value} P{f.review_priority} — {(f.analysis_summary or f.id)[:60]} [{f.id[:8]}]": f
        for f in filtered
    }
    selected_label = st.selectbox("Select Finding to Review", list(finding_labels.keys()), key="rev_selected_finding_label")
    finding = finding_labels[selected_label]

    obligation = obligation_repo.get_obligation_by_id(finding.obligation_id)
    clause = clause_repo.get_clause_by_id(obligation.clause_id) if obligation else None
    document = doc_repo.get_document_by_id(clause.document_id) if clause else None
    evidence_items = finding_repo.get_evidence_by_finding(finding.id)
    limitations = get_finding_limitation_reasons(finding)

    divider()
    left, right = st.columns(2)
    with left:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Finding & Regulatory Evidence</div>',
            unsafe_allow_html=True,
        )
        st.write(f"**Gap Status:** `{finding.status.value}` | **Severity:** `{finding.severity.value}` ({finding.severity_score}) | **Priority:** `{finding.review_priority_level.value}` (P{finding.review_priority})")
        st.write(f"**Review State:** `{finding.review_state.value}` | **Version:** `{finding.review_version}` | **Last Reviewed By:** `{finding.reviewed_by or 'Unreviewed'}`")
        if finding.analysis_summary:
            st.write(f"**Summary:** {finding.analysis_summary}")
        if finding.gap_description:
            st.write(f"**Gap Description:** {finding.gap_description}")
        if obligation:
            if document:
                st.caption(f"Document: {document.title} ({document.authority.value}) · Clause {clause.clause_number if clause else 'N/A'}")
            st.write(f"**Requirement:** {obligation.requirement}")
            st.code(obligation.source_quote, language=None)
            st.caption(f"Citation: {obligation.citation_status.value} · Page {obligation.source_page_number or 'N/A'}")
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Policy Evidence & Components</div>',
            unsafe_allow_html=True,
        )
        if finding.covered_components:
            st.write("**Covered:** " + ", ".join(finding.covered_components))
        if finding.missing_requirements:
            st.write("**Missing:** " + "; ".join(finding.missing_requirements))
        if finding.partial_requirements:
            st.write("**Partial:** " + "; ".join(finding.partial_requirements))
        if evidence_items:
            for item in evidence_items:
                with st.expander(
                    f"[{item.evidence_type.value}] {item.evidence_source or item.source_reference or 'Evidence'} "
                    f"(page={item.page_number or 'N/A'})"
                ):
                    st.write(item.evidence_text)
        else:
            notice("No internal policy evidence attached to this finding.")
        st.markdown("</div>", unsafe_allow_html=True)

    if limitations:
        notice("Evidence / Citation Limitations: " + " | ".join(limitations), kind="warn")

    divider()
    section_title("Submit Review Decision")

    if finding.review_state in {ReviewState.APPROVED, ReviewState.REJECTED}:
        notice(f"This finding is in terminal state <strong>{finding.review_state.value}</strong> (v{finding.review_version}). Further edits are disabled.")
    else:
        available_decisions = (
            [ReviewDecision.MARK_REANALYSIS_COMPLETED]
            if finding.review_state == ReviewState.REQUIRES_REANALYSIS
            else (
                [ReviewDecision.START_REVIEW, ReviewDecision.APPROVE, ReviewDecision.REJECT, ReviewDecision.REQUEST_REANALYSIS]
                if finding.review_state == ReviewState.PENDING
                else [ReviewDecision.APPROVE, ReviewDecision.REJECT, ReviewDecision.REQUEST_REANALYSIS]
            )
        )
        with st.form(key=f"finding_review_form_{finding.id}_{finding.review_version}"):
            decision_val = st.selectbox("Decision", [d.value for d in available_decisions], key=f"finding_decision_{finding.id}")
            ack_limitations = False
            if limitations:
                ack_limitations = st.checkbox(
                    "I explicitly acknowledge the evidence limitations above before approving.",
                    key=f"finding_ack_{finding.id}",
                )
            comment = st.text_area("Review Comment (required for Reject / Request Re-analysis / Limitation Approval)", key=f"finding_comment_{finding.id}")
            confirm = st.checkbox("Confirm and record this review decision in the immutable audit log", key=f"finding_confirm_{finding.id}")
            submitted = st.form_submit_button("Submit Decision", type="primary")

        if submitted:
            if not confirm:
                notice("Please check the confirmation box before recording a review decision.", kind="error")
            else:
                try:
                    result = submit_finding_decision(
                        finding_id=finding.id,
                        decision=ReviewDecision(decision_val),
                        reviewer=get_demo_reviewer_identity(),
                        comment=comment,
                        expected_review_version=finding.review_version,
                        acknowledge_limitations=ack_limitations,
                    )
                    notice(
                        f"Decision recorded: {result.previous_state} → {result.new_state} "
                        f"(v{result.new_review_version}, audit event <code>{result.review_event.id[:8]}</code>).",
                        kind="success",
                    )
                except CopilotError as exc:
                    notice(str(exc), kind="error")


def _render_actions_tab() -> None:
    section_title("Corrective Actions Review Queue")

    all_actions = action_repo.get_all_actions(current_only=True)
    c1, c2 = st.columns(2)
    state_filter = c1.selectbox("Review State", ["All"] + [s.value for s in ActionReviewState], key="rev_action_state")
    dept_values = sorted({a.department for a in all_actions if a.department})
    dept_filter = c2.selectbox("Department", ["All"] + dept_values, key="rev_action_dept")

    filtered = list(all_actions)
    if state_filter != "All":
        filtered = [a for a in filtered if a.review_state.value == state_filter]
    if dept_filter != "All":
        filtered = [a for a in filtered if a.department == dept_filter]

    if not filtered:
        empty_state("✦", "No corrective actions match the selected filters")
        return

    rows = [
        {
            "Action ID": a.id[:8],
            "Title": (a.approved_action_title or a.action_title or a.action_description)[:60],
            "Review State": a.review_state.value,
            "Department": a.approved_department or a.department or "—",
            "Owner Role": a.approved_owner_role or a.owner_role or "—",
            "Suggested Due": a.suggested_due_date or "—",
            "Approved Due": a.approved_due_date or "—",
            "Version": a.review_version,
        }
        for a in filtered
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    action_map = {
        f"[{a.review_state.value}] {(a.action_title or a.action_description)[:65]} [{a.id[:8]}]": a
        for a in filtered
    }
    selected_key = st.selectbox("Select Corrective Action to Review", list(action_map.keys()), key="rev_sel_action")
    action = action_map[selected_key]

    divider()
    left, right = st.columns(2)
    with left:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Original Recommendation (Immutable)</div>',
            unsafe_allow_html=True,
        )
        st.write(f"**Title:** {action.action_title or '—'}")
        st.write(f"**Description:** {action.action_description}")
        st.write(f"**Reason:** {action.action_reason or '—'}")
        st.write(f"**Department / Role:** `{action.department or '—'}` / `{action.owner_role or '—'}` | **Suggested Due:** `{action.suggested_due_date or 'Not determined'}`")
        st.write(f"**Verification Criteria:** {action.verification_criteria or '—'}")
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        if action.review_state in {ActionReviewState.APPROVED, ActionReviewState.REJECTED}:
            st.markdown(
                '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
                '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
                'letter-spacing:0.06em;margin-bottom:0.75rem;">Approved Values</div>',
                unsafe_allow_html=True,
            )
            st.write(f"**Review State:** `{action.review_state.value}` (v{action.review_version})")
            st.write(f"**Approved Description:** {action.approved_action_description or '—'}")
            st.write(f"**Department / Role:** `{action.approved_department or '—'}` / `{action.approved_owner_role or '—'}`")
            st.write(f"**Approved Due Date:** `{action.approved_due_date or '—'}`")
            st.markdown("</div>", unsafe_allow_html=True)
        else:
            available = [
                d for d in (
                    ReviewDecision.START_REVIEW, ReviewDecision.EDIT,
                    ReviewDecision.APPROVE, ReviewDecision.REJECT, ReviewDecision.REQUEST_REVISION,
                )
                if not (action.review_state != ActionReviewState.PENDING_REVIEW and d == ReviewDecision.START_REVIEW)
                and not (action.review_state == ActionReviewState.REVISION_REQUESTED and d == ReviewDecision.REQUEST_REVISION)
            ]
            with st.form(key=f"action_review_form_{action.id}_{action.review_version}"):
                edited_title = st.text_input("Approved Title", value=action.approved_action_title or action.action_title or "", key=f"act_title_{action.id}")
                edited_desc = st.text_area("Approved Description", value=action.approved_action_description or action.action_description, key=f"act_desc_{action.id}")
                d1, d2 = st.columns(2)
                edited_dept = d1.text_input("Approved Department", value=action.approved_department or action.department or "", key=f"act_dept_{action.id}")
                edited_role = d2.text_input("Approved Owner Role", value=action.approved_owner_role or action.owner_role or "", key=f"act_role_{action.id}")
                dt1, dt2 = st.columns(2)
                edited_due = dt1.text_input("Approved Due Date (YYYY-MM-DD)", value=action.approved_due_date or action.suggested_due_date or "", key=f"act_due_{action.id}")
                due_type_val = dt2.selectbox("Due Date Basis",
                    [DueDateType.INTERNAL_TARGET.value, DueDateType.REGULATORY_DEADLINE.value],
                    index=1 if action.approved_due_date_type == DueDateType.REGULATORY_DEADLINE else 0,
                    key=f"act_due_type_{action.id}")
                edited_verif = st.text_area("Approved Verification Criteria", value=action.approved_verification_criteria or action.verification_criteria or "", key=f"act_verif_{action.id}")
                decision_val = st.selectbox("Decision", [d.value for d in available], key=f"act_dec_{action.id}")
                comment = st.text_area("Reviewer Comment (required for Reject / Request Revision)", key=f"act_comment_{action.id}")
                confirm = st.checkbox("Confirm corrective action decision", key=f"act_confirm_{action.id}")
                submitted = st.form_submit_button("Submit Decision", type="primary")

            if submitted:
                if not confirm:
                    notice("Please confirm before submitting.", kind="error")
                else:
                    try:
                        edits = ApprovedActionData(
                            approved_action_title=edited_title.strip() or None,
                            approved_action_description=edited_desc.strip() or None,
                            approved_department=edited_dept.strip() or None,
                            approved_owner_role=edited_role.strip() or None,
                            approved_due_date=edited_due.strip() or None,
                            approved_due_date_type=DueDateType(due_type_val) if edited_due.strip() else None,
                            approved_verification_criteria=edited_verif.strip() or None,
                        )
                        result = submit_action_decision(
                            action_id=action.id,
                            decision=ReviewDecision(decision_val),
                            reviewer=get_demo_reviewer_identity(),
                            comment=comment,
                            expected_review_version=action.review_version,
                            approved_action_data=edits,
                        )
                        notice(
                            f"Decision recorded: {result.previous_state} → {result.new_state} "
                            f"(v{result.new_review_version}, audit event <code>{result.review_event.id[:8]}</code>).",
                            kind="success",
                        )
                    except CopilotError as exc:
                        notice(str(exc), kind="error")


def _render_amendments_tab() -> None:
    section_title("Policy Amendment Drafts — Review & Approval")
    notice(
        "Approving a policy amendment draft records compliance approval only. "
        "It does <strong>not</strong> alter or publish internal policy source documents.",
    )

    all_amendments = amendment_repo.get_all_amendments(current_only=True)
    f1, f2 = st.columns(2)
    state_filter = f1.selectbox("Review State", ["All"] + [s.value for s in AmendmentReviewState], key="rev_amd_state")
    type_filter = f2.selectbox("Amendment Type", ["All"] + [t.value for t in PolicyAmendmentType], key="rev_amd_type")

    filtered = list(all_amendments)
    if state_filter != "All":
        filtered = [d for d in filtered if d.review_state.value == state_filter]
    if type_filter != "All":
        filtered = [d for d in filtered if d.amendment_type.value == type_filter]

    if not filtered:
        empty_state("⬡", "No policy amendment drafts match the selected filters")
        return

    amd_map = {
        f"[{d.review_state.value}] {d.amendment_title} ({d.amendment_type.value}) [{d.id[:8]}]": d
        for d in filtered
    }
    selected_key = st.selectbox("Select Policy Amendment Draft", list(amd_map.keys()), key="rev_sel_amd")
    amendment = amd_map[selected_key]

    target_policy = policy_repo.get_policy_by_id(amendment.target_policy_id) if amendment.target_policy_id else None
    if target_policy:
        st.caption(f"Target Policy: {target_policy.title} · Section: {amendment.target_section or '—'} · Reference: {amendment.regulatory_reference or '—'}")

    c_exist, c_prop, c_app = st.columns(3)
    with c_exist:
        st.markdown("**Existing Policy Wording**")
        st.text_area("", value=amendment.existing_wording or "(New section — no existing text)", height=180, disabled=True, key=f"amd_ro_exist_{amendment.id}", label_visibility="collapsed")
    with c_prop:
        st.markdown("**AI Proposed Wording (Immutable)**")
        st.text_area("", value=amendment.proposed_wording or "(No wording proposed)", height=180, disabled=True, key=f"amd_ro_prop_{amendment.id}", label_visibility="collapsed")
    with c_app:
        st.markdown("**Current Approved Wording**")
        st.text_area("", value=amendment.approved_wording or "(Not yet approved)", height=180, disabled=True, key=f"amd_ro_app_{amendment.id}", label_visibility="collapsed")

    st.write(f"**Amendment Rationale:** {amendment.amendment_rationale}")

    if amendment.review_state in {AmendmentReviewState.APPROVED, AmendmentReviewState.REJECTED}:
        notice(f"Policy amendment is in state <strong>{amendment.review_state.value}</strong> (v{amendment.review_version}).")
    else:
        available = [
            d for d in (
                ReviewDecision.START_REVIEW, ReviewDecision.EDIT,
                ReviewDecision.APPROVE, ReviewDecision.REJECT, ReviewDecision.REQUEST_REVISION,
            )
            if not (amendment.review_state != AmendmentReviewState.PENDING_REVIEW and d == ReviewDecision.START_REVIEW)
            and not (amendment.review_state == AmendmentReviewState.REVISION_REQUESTED and d == ReviewDecision.REQUEST_REVISION)
        ]
        with st.form(key=f"amendment_review_form_{amendment.id}_{amendment.review_version}"):
            edited_title = st.text_input("Approved Amendment Title", value=amendment.approved_amendment_title or amendment.amendment_title, key=f"amd_title_{amendment.id}")
            edited_section = st.text_input("Approved Target Section", value=amendment.approved_target_section or amendment.target_section or "", key=f"amd_sec_{amendment.id}")
            edited_wording = st.text_area("Edited / Approved Policy Wording", value=amendment.approved_wording or amendment.proposed_wording or "", height=160, key=f"amd_word_{amendment.id}")
            decision_val = st.selectbox("Decision", [d.value for d in available], key=f"amd_dec_{amendment.id}")
            comment = st.text_area("Reviewer Comments (required for Reject / Request Revision)", key=f"amd_comment_{amendment.id}")
            confirm = st.checkbox("Confirm policy amendment review decision", key=f"amd_confirm_{amendment.id}")
            submitted = st.form_submit_button("Submit Decision", type="primary")

        if submitted:
            if not confirm:
                notice("Please confirm before submitting.", kind="error")
            else:
                try:
                    edits = ApprovedAmendmentData(
                        approved_amendment_title=edited_title.strip() or None,
                        approved_target_section=edited_section.strip() or None,
                        approved_wording=edited_wording.strip() or None,
                        reviewer_comments=comment.strip() or None,
                    )
                    result = submit_amendment_decision(
                        amendment_id=amendment.id,
                        decision=ReviewDecision(decision_val),
                        reviewer=get_demo_reviewer_identity(),
                        comment=comment,
                        expected_review_version=amendment.review_version,
                        approved_amendment_data=edits,
                    )
                    notice(
                        f"Decision recorded: {result.previous_state} → {result.new_state} "
                        f"(v{result.new_review_version}, audit event <code>{result.review_event.id[:8]}</code>).",
                        kind="success",
                    )
                except CopilotError as exc:
                    notice(str(exc), kind="error")


def _render_audit_tab() -> None:
    section_title("Append-Only Audit History")
    notice("Audit records are immutable — enforced by database triggers and repository guards.")

    events = review_repo.get_all_review_events()
    if not events:
        empty_state("⊞", "No audit events recorded yet", "Review decisions will appear here after submission.")
        return

    c1, c2, c3 = st.columns(3)
    ent_filter = c1.selectbox("Entity Type", ["All"] + [e.value for e in ReviewEntityType], key="audit_ent_filter")
    reviewer_opts = sorted({e.reviewer_id for e in events})
    rev_filter = c2.selectbox("Reviewer", ["All"] + reviewer_opts, key="audit_rev_filter")
    dec_opts = sorted({e.decision.value for e in events})
    dec_filter = c3.selectbox("Decision", ["All"] + dec_opts, key="audit_dec_filter")

    filtered_events = list(reversed(events))
    if ent_filter != "All":
        filtered_events = [e for e in filtered_events if e.entity_type.value == ent_filter]
    if rev_filter != "All":
        filtered_events = [e for e in filtered_events if e.reviewer_id == rev_filter]
    if dec_filter != "All":
        filtered_events = [e for e in filtered_events if e.decision.value == dec_filter]

    rows = [
        {
            "Timestamp (UTC)": e.timestamp,
            "Entity Type": e.entity_type.value,
            "Entity ID": e.entity_id[:8],
            "Reviewer": e.reviewer_display_name or e.reviewer_id,
            "Decision": e.decision.value,
            "Transition": f"{e.previous_state or '—'} → {e.new_state or '—'}",
            "Comment": (e.comment or "")[:80],
        }
        for e in filtered_events
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    divider()
    for ev in filtered_events[:25]:
        with st.expander(
            f"{ev.timestamp} | {ev.entity_type.value} {ev.entity_id[:8]} | "
            f"{ev.decision.value} ({ev.previous_state} → {ev.new_state})"
        ):
            st.write(f"**Event ID:** `{ev.id}` | **Reviewer:** `{ev.reviewer_id}` (`{ev.reviewer_display_name or ev.reviewer_id}`)")
            if ev.comment:
                st.write(f"**Comment:** {ev.comment}")
            col_old, col_new = st.columns(2)
            col_old.caption("Before")
            col_old.code(ev.old_value or "(none)", language="json")
            col_new.caption("After")
            col_new.code(ev.new_value or "(none)", language="json")


def main() -> None:
    st.set_page_config(page_title="Review & Approvals | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    initialize_database()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Review & Approvals",
        "Human-in-the-loop governance — no finding, action, or amendment is automatically approved",
    )

    _render_reviewer_banner()
    _render_dashboard_metrics()

    divider()
    tab_f, tab_a, tab_p, tab_h = st.tabs([
        "Findings Review", "Corrective Actions", "Policy Amendment Drafts", "Audit History",
    ])
    with tab_f:
        _render_findings_tab()
    with tab_a:
        _render_actions_tab()
    with tab_p:
        _render_amendments_tab()
    with tab_h:
        _render_audit_tab()


if __name__ == "__main__":
    main()
