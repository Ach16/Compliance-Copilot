"""Remediation Tracking — Implementation Lifecycle, Evidence Collection & Closure Verification."""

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
    divider, notice, empty_state, kpi_row,
)
from app.components.sidebar import render_sidebar
from core import get_application_status, initialize_application
from core.evidence_management import (
    ALLOWED_EVIDENCE_EXTENSIONS,
    link_existing_evidence_to_action,
    read_evidence_bytes,
    submit_evidence_file,
    verify_evidence_decision,
)
from core.remediation import (
    assign_remediation_action,
    attach_and_verify_policy_amendment,
    close_remediation_action,
    evaluate_due_date_status,
    get_eligible_remediation_actions,
    get_remediation_dashboard_metrics,
    update_remediation_due_date,
    update_remediation_progress,
)
from core.review_workflow import get_demo_reviewer_identity
from database.db import initialize_database
from database.repositories import findings as finding_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import remediation as rem_repo
from database.repositories import remediation_events as rem_event_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.schemas import (
    AmendmentReviewState,
    AssignmentRequest,
    ClosureDecision,
    ClosureOutcome,
    DueDateUpdateRequest,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    RemediationEvidenceType,
    RemediationStatus,
    RemediationUpdate,
)
from utils.date_utils import utc_now
from utils.exceptions import CopilotError, DuplicateEvidenceError


def _render_identity_notice() -> None:
    reviewer = get_demo_reviewer_identity()
    notice(
        f"<strong>Active Operator:</strong> {reviewer.display_name} "
        f"(ID: <code>{reviewer.reviewer_id}</code>, Role: <code>{reviewer.role}</code>). "
        "No automatic closure, automatic evidence acceptance, or automatic policy publishing occurs.",
    )


def _render_dashboard() -> None:
    metrics = get_remediation_dashboard_metrics()
    section_title("Remediation & Evidence Overview")

    kpi_row([
        {"label": "Approved Actions", "value": metrics.total_approved_actions, "sub": "Eligible for tracking"},
        {"label": "Not Started", "value": metrics.status_counts.get(RemediationStatus.NOT_STARTED.value, 0)},
        {"label": "In Progress", "value": metrics.status_counts.get(RemediationStatus.IN_PROGRESS.value, 0), "variant": "accent"},
        {"label": "Blocked", "value": metrics.status_counts.get(RemediationStatus.BLOCKED.value, 0), "variant": "red"},
        {"label": "Awaiting Evidence", "value": metrics.status_counts.get(RemediationStatus.PENDING_EVIDENCE.value, 0), "variant": "amber"},
        {
            "label": "Awaiting Verification",
            "value": (
                metrics.status_counts.get(RemediationStatus.EVIDENCE_SUBMITTED.value, 0)
                + metrics.status_counts.get(RemediationStatus.VERIFICATION_IN_PROGRESS.value, 0)
            ),
            "variant": "amber",
        },
        {"label": "Completed", "value": metrics.status_counts.get(RemediationStatus.COMPLETED.value, 0), "variant": "green"},
    ])

    st.markdown("<div style='margin-top:0.75rem;'></div>", unsafe_allow_html=True)

    d1, d2, d3, e1, e2, e3 = st.columns(6)
    d1.metric("Overdue (Target)", metrics.overdue_count)
    d2.metric("Due Soon", metrics.due_soon_count)
    d3.metric("On Track", metrics.on_track_count)
    e1.metric(
        "Evidence Submitted",
        metrics.evidence_counts.get(RemediationEvidenceStatus.SUBMITTED.value, 0)
        + metrics.evidence_counts.get(RemediationEvidenceStatus.UNDER_REVIEW.value, 0),
    )
    e2.metric("Evidence Accepted", metrics.evidence_counts.get(RemediationEvidenceStatus.ACCEPTED.value, 0))
    e3.metric(
        "Evidence Rejected / More Req.",
        metrics.evidence_counts.get(RemediationEvidenceStatus.REJECTED.value, 0)
        + metrics.evidence_counts.get(RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED.value, 0),
    )
    st.caption(
        "Internal target dates are tracked separately from regulatory deadlines. "
        "Submitted evidence is never counted as accepted until verified by an authorized reviewer."
    )


def _select_eligible_action():
    actions = get_eligible_remediation_actions()
    if not actions:
        empty_state(
            "↺",
            "No approved corrective actions in the remediation queue",
            "Approve corrective actions on the Review & Approvals page first.",
        )
        return None

    rows = []
    for a in actions:
        due = evaluate_due_date_status(a)
        rows.append({
            "Action ID": a.id[:8],
            "Title": (a.approved_action_title or a.action_title or a.action_description)[:55],
            "Status": a.remediation_status.value,
            "Progress %": a.progress_percentage,
            "Assigned Role": a.assigned_role or a.approved_owner_role or a.owner_role or "—",
            "Effective Target": due.effective_due_date or "—",
            "Due Posture": "Overdue" if due.is_overdue else ("Due Soon" if due.is_due_soon else "On Track"),
            "Regulatory Deadline": a.regulatory_deadline or "—",
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    action_map = {
        f"[{a.remediation_status.value} · {a.progress_percentage}%] "
        f"{(a.approved_action_title or a.action_title or a.action_description)[:65]} [{a.id[:8]}]": a
        for a in actions
    }
    selected_label = st.selectbox(
        "Select Approved Corrective Action",
        list(action_map.keys()),
        key="rem_selected_action",
    )
    return action_map[selected_label]


def _render_tracking_tab(action) -> None:
    section_title("Assignment, Progress, Blockers & Deadlines")
    finding = finding_repo.get_finding_by_id(action.finding_id)
    due = evaluate_due_date_status(action)

    if due.is_overdue:
        notice(
            f"<strong>Overdue Action:</strong> Effective target date (<code>{due.effective_due_date}</code>) has passed.",
            kind="error",
        )

    info_l, info_r = st.columns(2)
    with info_l:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Action Scope</div>',
            unsafe_allow_html=True,
        )
        st.write(f"**Approved Title:** {action.approved_action_title or action.action_title or '—'}")
        st.write(f"**Approved Description:** {action.approved_action_description or action.action_description}")
        st.write(f"**Verification Criteria:** {action.approved_verification_criteria or action.verification_criteria or 'Not specified'}")
        if finding:
            st.write(
                f"**Parent Finding:** `{finding.id[:8]}` · Gap Status: `{finding.status.value}` · "
                f"Finding Remediation: `{finding.remediation_status.value}`"
            )
        st.markdown("</div>", unsafe_allow_html=True)

    with info_r:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:1rem 1.25rem;">'
            '<div style="font-size:0.8rem;font-weight:600;color:#64748B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.75rem;">Execution Status</div>',
            unsafe_allow_html=True,
        )
        st.write(
            f"**Remediation Status:** `{action.remediation_status.value}` · "
            f"**Progress:** `{action.progress_percentage}%` (v{action.remediation_version})"
        )
        st.progress(max(0, min(100, int(action.progress_percentage))) / 100.0)
        st.write(
            f"**Assigned Dept / Role:** `{action.assigned_department or action.approved_department or '—'}` / "
            f"`{action.assigned_role or action.approved_owner_role or '—'}`"
        )
        st.write(
            f"**Assigned Owner:** `{action.assigned_display_name or action.assigned_owner or 'Role-based only'}`"
        )
        st.write(
            f"**Approved Due Date:** `{action.approved_due_date or '—'}` · "
            f"**Current Target:** `{due.effective_due_date or '—'}` · "
            f"**Regulatory Deadline:** `{action.regulatory_deadline or '—'}`"
        )
        st.markdown("</div>", unsafe_allow_html=True)

    divider()
    col_assign, col_prog = st.columns(2)
    with col_assign:
        st.markdown("**Assignment / Reassignment**")
        with st.form(key=f"assign_form_{action.id}_{action.assignment_version}"):
            dept = st.text_input(
                "Assigned Department",
                value=action.assigned_department or action.approved_department or action.department or "",
            )
            role = st.text_input(
                "Assigned Functional Role",
                value=action.assigned_role or action.approved_owner_role or action.owner_role or "",
            )
            owner_id = st.text_input(
                "Assigned User ID (optional; blank for role-based)",
                value=action.assigned_owner or "",
            )
            owner_name = st.text_input(
                "Assigned Display Name (optional)",
                value=action.assigned_display_name or "",
            )
            notes = st.text_input("Assignment Notes / Reassignment Reason", value="")
            save_assign = st.form_submit_button("Save Assignment", type="primary")
        if save_assign:
            try:
                updated, _ = assign_remediation_action(
                    AssignmentRequest(
                        action_id=action.id,
                        assigned_department=dept.strip() or None,
                        assigned_role=role.strip() or None,
                        assigned_owner=owner_id.strip() or None,
                        assigned_display_name=owner_name.strip() or None,
                        assignment_notes=notes.strip() or None,
                        reason=notes.strip() or None,
                        expected_assignment_version=action.assignment_version,
                    ),
                    reviewer=get_demo_reviewer_identity(),
                )
                notice(f"Assignment updated (version {updated.assignment_version}).", kind="success")
            except CopilotError as exc:
                notice(str(exc), kind="error")

    with col_prog:
        st.markdown("**Progress, Status & Blocker Update**")
        if action.remediation_status in {RemediationStatus.COMPLETED, RemediationStatus.CANCELLED}:
            notice(f"Action is in terminal state <strong>{action.remediation_status.value}</strong>. Reopen in the Verification & Closure tab if needed.")
        else:
            selectable_statuses = [
                RemediationStatus.IN_PROGRESS.value,
                RemediationStatus.BLOCKED.value,
                RemediationStatus.PENDING_EVIDENCE.value,
                RemediationStatus.EVIDENCE_SUBMITTED.value,
                RemediationStatus.VERIFICATION_IN_PROGRESS.value,
                RemediationStatus.REWORK_REQUIRED.value,
                RemediationStatus.CANCELLED.value,
            ]
            with st.form(key=f"progress_form_{action.id}_{action.remediation_version}"):
                new_status_val = st.selectbox("Target Remediation Status", selectable_statuses)
                progress_val = st.slider(
                    "Implementation Progress % (100% does not auto-complete)",
                    min_value=0,
                    max_value=100,
                    value=int(action.progress_percentage),
                )
                impl_notes = st.text_area("Implementation Notes", value=action.implementation_notes or "")
                b_desc = st.text_input("Blocker Description (required if BLOCKED)", value="")
                b_reason = st.text_input("Blocker Reason (required if BLOCKED)", value="")
                exp_date = st.text_input("Expected Completion Date (YYYY-MM-DD, optional)", value=action.expected_completion_date or "")
                comment = st.text_input("Update Comment / Resolution Notes", value="")
                save_prog = st.form_submit_button("Update Status", type="primary")
            if save_prog:
                try:
                    target_enum = RemediationStatus(new_status_val)
                    req_prog = (
                        progress_val
                        if target_enum in {RemediationStatus.IN_PROGRESS, RemediationStatus.REWORK_REQUIRED}
                        else None
                    )
                    updated, _ = update_remediation_progress(
                        RemediationUpdate(
                            action_id=action.id,
                            new_status=target_enum,
                            progress_percentage=req_prog,
                            implementation_notes=impl_notes.strip() or None,
                            blocker_description=b_desc.strip() or None,
                            blocker_reason=b_reason.strip() or None,
                            expected_completion_date=exp_date.strip() or None,
                            expected_remediation_version=action.remediation_version,
                            comment=comment.strip() or None,
                        ),
                        reviewer=get_demo_reviewer_identity(),
                    )
                    notice(
                        f"Status updated to <strong>{updated.remediation_status.value}</strong> "
                        f"({updated.progress_percentage}%, v{updated.remediation_version}).",
                        kind="success",
                    )
                except CopilotError as exc:
                    notice(str(exc), kind="error")

    with st.expander("Update Internal Target Due Date (Preserves Regulatory & Approved Dates)"):
        with st.form(key=f"due_date_form_{action.id}_{action.remediation_version}"):
            new_due = st.text_input(
                "New Internal Target Date (YYYY-MM-DD)",
                value=action.remediation_due_date or action.approved_due_date or "",
            )
            reason = st.text_input("Reason for Due Date Change (Required)")
            save_due = st.form_submit_button("Save Internal Due Date")
        if save_due:
            try:
                updated, _ = update_remediation_due_date(
                    DueDateUpdateRequest(
                        action_id=action.id,
                        new_due_date=new_due.strip(),
                        reason=reason.strip(),
                        expected_remediation_version=action.remediation_version,
                    ),
                    reviewer=get_demo_reviewer_identity(),
                )
                notice(f"Internal due date updated to <code>{updated.remediation_due_date}</code>.", kind="success")
            except CopilotError as exc:
                notice(str(exc), kind="error")

    blockers = rem_repo.get_blockers_for_action(action.id)
    if blockers:
        divider()
        section_title("Blocker History")
        b_rows = [
            {
                "Identified At": b.identified_at,
                "Description": b.blocker_description,
                "Reason": b.blocker_reason,
                "Resolved": "Yes" if b.is_resolved else "Open",
                "Resolution": b.resolution_description or "—",
            }
            for b in blockers
        ]
        st.dataframe(pd.DataFrame(b_rows), use_container_width=True, hide_index=True)


def _render_evidence_submission_tab(action) -> None:
    section_title("Evidence Submission & Policy Linkage")
    st.caption(
        f"Supported formats: {', '.join(sorted(ALLOWED_EVIDENCE_EXTENSIONS))}. "
        "Submitted evidence requires human verification before it can support action closure."
    )

    amendments = [
        d
        for d in amendment_repo.get_amendments_by_finding(action.finding_id, current_only=True)
        if d.review_state == AmendmentReviewState.APPROVED
    ]
    amd_opts = {"None": None}
    for d in amendments:
        amd_opts[f"{d.amendment_title} [{d.id[:8]}]"] = d.id

    with st.form(key=f"ev_upload_form_{action.id}"):
        uploaded = st.file_uploader(
            "Upload Supporting Implementation Evidence",
            type=[ext.lstrip(".") for ext in sorted(ALLOWED_EVIDENCE_EXTENSIONS)],
        )
        ev_type = st.selectbox("Evidence Type", [t.value for t in RemediationEvidenceType])
        ev_title = st.text_input("Evidence Title")
        ev_desc = st.text_area("Evidence Description (explain what this proves)")
        submitted_by = st.text_input("Submitted By (Implementer ID)", value="remediation_implementer")
        sel_amd = st.selectbox("Related Approved Policy Amendment (optional)", list(amd_opts.keys()))
        submit_btn = st.form_submit_button("Submit Implementation Evidence", type="primary")

    if submit_btn:
        if uploaded is None:
            notice("Please select an evidence file to upload.", kind="error")
        else:
            try:
                rec = submit_evidence_file(
                    action_id=action.id,
                    evidence_type=RemediationEvidenceType(ev_type),
                    title=ev_title,
                    description=ev_desc,
                    original_filename=uploaded.name,
                    file_bytes=uploaded.getvalue(),
                    mime_type=uploaded.type,
                    submitted_by=submitted_by.strip() or "remediation_implementer",
                    linked_amendment_id=amd_opts[sel_amd],
                )
                notice(
                    f"Evidence <strong>{rec.title}</strong> stored safely (status: <code>{rec.evidence_status.value}</code>, "
                    f"SHA-256: <code>{rec.file_hash[:12]}…</code>).",
                    kind="success",
                )
            except DuplicateEvidenceError as dup_exc:
                notice(str(dup_exc), kind="warn")
                if dup_exc.existing_evidence is not None:
                    st.session_state[f"dup_ev_id_{action.id}"] = dup_exc.existing_evidence.id
            except CopilotError as exc:
                notice(str(exc), kind="error")

    dup_ev_id = st.session_state.get(f"dup_ev_id_{action.id}")
    if dup_ev_id:
        if st.button("Explicitly Link Existing Duplicate Evidence to This Action", key=f"link_dup_{action.id}"):
            try:
                link_existing_evidence_to_action(
                    evidence_id=dup_ev_id,
                    target_action_id=action.id,
                    relationship_description="Explicitly linked shared evidence file",
                    reviewer=get_demo_reviewer_identity(),
                )
                notice("Existing evidence file linked to this corrective action.", kind="success")
                st.session_state.pop(f"dup_ev_id_{action.id}", None)
            except CopilotError as exc:
                notice(str(exc), kind="error")

    if amendments:
        with st.expander("Link & Verify Updated Policy Document Version for Approved Amendment"):
            all_policies = policy_repo.get_all_policies(active_only=False)
            pol_opts = {
                f"{p.title} v{p.version_number} ({p.source_type.value}) [{p.id[:8]}]": p.id
                for p in all_policies
            }
            if pol_opts:
                with st.form(key=f"amd_verify_form_{action.id}"):
                    amd_choice = st.selectbox("Approved Amendment Draft", list(amd_opts.keys())[1:])
                    pol_choice = st.selectbox("Updated Policy Document Version", list(pol_opts.keys()))
                    verified_flag = st.checkbox("Verify approved wording is incorporated in updated policy version")
                    verif_notes = st.text_area("Amendment Incorporation Verification Notes")
                    amd_submit = st.form_submit_button("Save Policy Amendment Linkage", type="primary")
                if amd_submit:
                    try:
                        updated, _ = attach_and_verify_policy_amendment(
                            action_id=action.id,
                            amendment_id=amd_opts[amd_choice],
                            updated_policy_document_id=pol_opts[pol_choice],
                            verified=verified_flag,
                            verification_notes=verif_notes,
                            reviewer=get_demo_reviewer_identity(),
                            expected_remediation_version=action.remediation_version,
                        )
                        notice(f"Linked updated policy version to approved amendment (v{updated.remediation_version}).", kind="success")
                    except CopilotError as exc:
                        notice(str(exc), kind="error")


def _render_verification_and_closure_tab(action) -> None:
    section_title("Evidence Verification & Closure Review")
    ev_list = rem_evidence_repo.get_evidence_for_action(action.id)
    reviewer = get_demo_reviewer_identity()

    if not ev_list:
        empty_state("⊞", "No evidence items linked yet", "Submit implementation evidence in the Evidence Submission tab.")
    else:
        for ev in ev_list:
            with st.expander(
                f"[{ev.evidence_status.value}] {ev.title} ({ev.evidence_type.value}) · "
                f"{ev.original_file_name} ({ev.file_size} bytes)"
            ):
                st.write(f"**Description:** {ev.description}")
                st.write(
                    f"**Submitted By:** `{ev.submitted_by}` at `{ev.submitted_at}` · "
                    f"**SHA-256:** `{ev.file_hash[:16]}…` · **Version:** `{ev.evidence_version}`"
                )
                try:
                    _, payload = read_evidence_bytes(
                        evidence_id=ev.id,
                        action_id=action.id,
                        reviewer=reviewer,
                    )
                    st.download_button(
                        label="Download Verified Evidence File",
                        data=payload,
                        file_name=ev.original_file_name,
                        mime=ev.mime_type,
                        key=f"dl_ev_{ev.id}",
                    )
                except CopilotError as exc:
                    notice(f"File access warning: {exc}", kind="error")

                if ev.evidence_status not in {
                    RemediationEvidenceStatus.ACCEPTED,
                    RemediationEvidenceStatus.REJECTED,
                }:
                    with st.form(key=f"ver_ev_{ev.id}_{ev.evidence_version}"):
                        dec = st.selectbox(
                            "Verification Decision",
                            [
                                RemediationEvidenceStatus.UNDER_REVIEW.value,
                                RemediationEvidenceStatus.ACCEPTED.value,
                                RemediationEvidenceStatus.REJECTED.value,
                                RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED.value,
                            ],
                        )
                        v_notes = st.text_area(
                            "Verification Notes / Reason (required for Acceptance, Rejection, or More Evidence)",
                            value=ev.verification_notes or "",
                        )
                        allow_self = st.checkbox(
                            "Demo Exception: Allow reviewer to verify own submission (documented only)",
                            value=False,
                        )
                        v_btn = st.form_submit_button("Record Evidence Decision", type="primary")
                    if v_btn:
                        try:
                            upd_ev, _ = verify_evidence_decision(
                                EvidenceVerificationDecision(
                                    evidence_id=ev.id,
                                    decision=RemediationEvidenceStatus(dec),
                                    reviewer_id=reviewer.reviewer_id,
                                    verification_notes=v_notes.strip() or None,
                                    comment=v_notes.strip() or None,
                                    expected_evidence_version=ev.evidence_version,
                                ),
                                reviewer=reviewer,
                                expected_action_id=action.id,
                                allow_self_verification=allow_self,
                            )
                            notice(f"Evidence status updated to <strong>{upd_ev.evidence_status.value}</strong>.", kind="success")
                        except CopilotError as exc:
                            notice(str(exc), kind="error")

    divider()
    section_title("Final Action Closure / Reopening Verification")
    accepted_ev = [e for e in ev_list if e.evidence_status == RemediationEvidenceStatus.ACCEPTED]
    st.write(
        f"**Accepted Evidence:** `{len(accepted_ev)}` / `{len(ev_list)}` · "
        f"**Verification Criteria:** {action.approved_verification_criteria or action.verification_criteria or 'Missing'}"
    )

    is_terminal = action.remediation_status in {
        RemediationStatus.COMPLETED,
        RemediationStatus.CANCELLED,
    }
    outcome_choices = (
        [ClosureOutcome.REOPENED.value]
        if is_terminal
        else [ClosureOutcome.CLOSED_VERIFIED.value, ClosureOutcome.CLOSURE_REJECTED.value]
    )

    with st.form(key=f"closure_form_{action.id}_{action.remediation_version}"):
        outcome_val = st.selectbox("Closure Decision", outcome_choices)
        selected_acc_ids = st.multiselect(
            "Accepted Evidence Supporting Closure",
            [e.id for e in accepted_ev],
            default=[e.id for e in accepted_ev],
        )
        actual_date = st.text_input(
            "Actual Completion Date (YYYY-MM-DD)",
            value=action.actual_completion_date or utc_now().date().isoformat(),
        )
        ver_summary = st.text_area("Verification Summary against Completion Criteria")
        closure_comment = st.text_area("Authorized Closure / Reopen Comments")
        confirm = st.checkbox("I confirm completion criteria and evidence verification status.")
        c_btn = st.form_submit_button("Submit Closure Decision", type="primary")

    if c_btn:
        if not confirm:
            notice("Please confirm before submitting the closure decision.", kind="error")
        else:
            try:
                closed_act, _ = close_remediation_action(
                    ClosureDecision(
                        action_id=action.id,
                        decision=ClosureOutcome(outcome_val),
                        reviewer_id=reviewer.reviewer_id,
                        verification_summary=ver_summary.strip(),
                        accepted_evidence_ids=selected_acc_ids,
                        actual_completion_date=actual_date.strip() or None,
                        closure_comment=closure_comment.strip(),
                        expected_remediation_version=action.remediation_version,
                    ),
                    reviewer=reviewer,
                )
                notice(
                    f"Closure decision recorded: status <strong>{closed_act.remediation_status.value}</strong> "
                    f"(v{closed_act.remediation_version}).",
                    kind="success",
                )
            except CopilotError as exc:
                notice(str(exc), kind="error")


def _render_history_tab(action) -> None:
    section_title("Remediation Execution & Verification History")
    events = rem_event_repo.get_remediation_events_for_action(action.id)
    if not events:
        empty_state("↺", "No remediation events recorded yet for this action")
        return

    rows = [
        {
            "Timestamp": e.created_at,
            "Entity": e.entity_type.value,
            "Event": e.event_type,
            "Transition": f"{e.previous_status or '—'} → {e.new_status or '—'}",
            "Actor": e.actor_display_name or e.actor_id,
            "Comment": (e.comment or "")[:90],
        }
        for e in reversed(events)
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Remediation Tracking | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    initialize_database()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Remediation Tracking",
        "Track approved corrective actions from assignment through evidence collection to verified closure",
    )

    _render_identity_notice()
    _render_dashboard()
    divider()

    selected_action = _select_eligible_action()
    if selected_action is None:
        return

    tab_track, tab_ev, tab_verify, tab_hist = st.tabs([
        "Action Tracking & Assignment",
        "Evidence Submission",
        "Evidence Verification & Closure",
        "Remediation History",
    ])
    with tab_track:
        _render_tracking_tab(selected_action)
    with tab_ev:
        _render_evidence_submission_tab(selected_action)
    with tab_verify:
        _render_verification_and_closure_tab(selected_action)
    with tab_hist:
        _render_history_tab(selected_action)


if __name__ == "__main__":
    main()
