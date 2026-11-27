"""Overview — Compliance Posture Dashboard."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st
import plotly.graph_objects as go

from app.components.design_system import (
    inject_global_css, page_header, section_title,
    divider, kpi_row, empty_state, notice, status_badge,
)
from app.components.sidebar import render_sidebar
from core import get_application_status, initialize_application
from database.db import initialize_database


def _load_metrics() -> dict:
    """Load all dashboard metrics directly from repositories."""
    from database.repositories import documents as doc_repo
    from database.repositories import obligations as obl_repo
    from database.repositories import findings as finding_repo
    from database.repositories import reviews as review_repo
    from database.repositories import actions as action_repo
    from database.repositories import remediation as rem_repo
    from database.schemas import FindingStatus, ReviewState, SeverityLevel, RemediationStatus

    docs = doc_repo.get_all_documents()
    obligations = [o for doc in docs for o in obl_repo.get_obligations_by_document(doc.id)]
    findings = [f for f in finding_repo.get_findings() if f.is_current]
    review_events = review_repo.get_all_review_events()
    actions = action_repo.get_all_actions(current_only=True)

    # Findings breakdown
    compliant = sum(1 for f in findings if f.status == FindingStatus.COMPLIANT)
    partial = sum(1 for f in findings if f.status == FindingStatus.PARTIAL)
    non_compliant = sum(1 for f in findings if f.status == FindingStatus.NON_COMPLIANT)
    no_policy = sum(1 for f in findings if f.status == FindingStatus.NO_POLICY)
    manual_check = sum(1 for f in findings if f.status == FindingStatus.MANUAL_CHECK)
    not_applicable = sum(1 for f in findings if f.status == FindingStatus.NOT_APPLICABLE)

    # Severity
    critical = sum(1 for f in findings if f.severity == SeverityLevel.CRITICAL)
    high = sum(1 for f in findings if f.severity == SeverityLevel.HIGH)
    medium = sum(1 for f in findings if f.severity == SeverityLevel.MEDIUM)
    low = sum(1 for f in findings if f.severity == SeverityLevel.LOW)

    # Pending reviews
    from database.schemas import ReviewState
    pending_reviews = sum(
        1 for f in findings
        if f.review_state in {ReviewState.PENDING, ReviewState.IN_REVIEW}
    )

    # Open corrective actions
    from database.schemas import ActionReviewState
    open_actions = sum(
        1 for a in actions
        if a.review_state == ActionReviewState.APPROVED
    )

    # Remediation metrics
    try:
        from core.remediation import get_remediation_dashboard_metrics
        from database.schemas import RemediationStatus
        rem = get_remediation_dashboard_metrics()
        overdue = rem.overdue_count
        completed_rem = rem.status_counts.get(RemediationStatus.COMPLETED.value, 0)
        in_progress_rem = rem.status_counts.get(RemediationStatus.IN_PROGRESS.value, 0)
    except Exception:
        overdue = 0
        completed_rem = 0
        in_progress_rem = 0

    # Regulator distribution via obligations -> clauses -> documents
    from database.repositories import clauses as clause_repo
    doc_auth_by_id = {doc.id: doc.authority.value for doc in docs}
    obl_by_reg: dict[str, int] = {}
    for obl in obligations:
        clause = clause_repo.get_clause_by_id(obl.clause_id)
        if clause and clause.document_id in doc_auth_by_id:
            auth = doc_auth_by_id[clause.document_id]
            obl_by_reg[auth] = obl_by_reg.get(auth, 0) + 1

    # Remediation status counts for progress chart
    rem_counts: dict[str, int] = {}
    try:
        from core.remediation import get_remediation_dashboard_metrics
        rem = get_remediation_dashboard_metrics()
        rem_counts = {
            "Completed": rem.status_counts.get(RemediationStatus.COMPLETED.value, 0),
            "In Progress": rem.status_counts.get(RemediationStatus.IN_PROGRESS.value, 0),
            "Blocked": rem.status_counts.get(RemediationStatus.BLOCKED.value, 0),
            "Overdue": rem.overdue_count,
        }
    except Exception:
        rem_counts = {"Completed": 0, "In Progress": 0, "Blocked": 0, "Overdue": 0}

    # Recent activity feed (documents, review events)
    activity: list[dict[str, str]] = []
    for doc in docs:
        activity.append({
            "timestamp": str(doc.created_at or ""),
            "type": "Document",
            "detail": f"Ingested {doc.title} ({doc.authority.value})",
        })
    for ev in review_events:
        activity.append({
            "timestamp": str(ev.timestamp or ""),
            "type": "Review",
            "detail": f"{ev.entity_type.value}: {ev.decision.value} ({ev.previous_state or '—'} → {ev.new_state or '—'})",
        })
    activity.sort(key=lambda x: x["timestamp"], reverse=True)

    return {
        "total_docs": len(docs),
        "total_obligations": len(obligations),
        "compliant": compliant,
        "partial": partial,
        "non_compliant": non_compliant,
        "no_policy": no_policy,
        "manual_check": manual_check,
        "not_applicable": not_applicable,
        "critical": critical,
        "high": high,
        "medium": medium,
        "low": low,
        "total_findings": len(findings),
        "pending_reviews": pending_reviews,
        "open_actions": open_actions,
        "overdue": overdue,
        "completed_rem": completed_rem,
        "in_progress_rem": in_progress_rem,
        "total_audit_events": len(review_events),
        "obl_by_reg": obl_by_reg,
        "rem_counts": rem_counts,
        "recent_activity": activity[:8],
    }


def _compliance_donut(m: dict) -> go.Figure:
    labels = ["Compliant", "Partial", "Non-Compliant", "No Policy", "Manual Check", "N/A"]
    values = [m["compliant"], m["partial"], m["non_compliant"], m["no_policy"], m["manual_check"], m["not_applicable"]]
    colors = ["#16A34A", "#D97706", "#DC2626", "#7C3AED", "#F59E0B", "#94A3B8"]
    fig = go.Figure(go.Pie(
        labels=labels, values=values, hole=0.6,
        marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
        textinfo="percent",
        hovertemplate="%{label}: %{value}<extra></extra>",
    ))
    fig.update_layout(
        showlegend=True,
        legend=dict(orientation="v", x=1.02, y=0.5, font=dict(size=11, color="#64748B")),
        margin=dict(l=0, r=10, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=260,
        annotations=[dict(text=f"<b>{m['total_findings']}</b><br><span style='font-size:10px'>findings</span>",
                          x=0.5, y=0.5, font=dict(size=16, color="#0F172A"), showarrow=False)],
    )
    return fig


def _severity_bar(m: dict) -> go.Figure:
    cats = ["Critical", "High", "Medium", "Low"]
    vals = [m["critical"], m["high"], m["medium"], m["low"]]
    colors = ["#DC2626", "#EA580C", "#D97706", "#16A34A"]
    fig = go.Figure(go.Bar(
        x=cats, y=vals, marker_color=colors,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=0, r=0, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=240,
        yaxis=dict(showgrid=True, gridcolor="#F1F5F9", zeroline=False, tickfont=dict(size=11)),
        xaxis=dict(tickfont=dict(size=12, color="#0F172A")),
        showlegend=False,
    )
    return fig


def _regulator_bar(m: dict) -> go.Figure | None:
    obl_by_reg = m.get("obl_by_reg", {})
    if not obl_by_reg:
        return None
    labels = list(obl_by_reg.keys())
    vals = list(obl_by_reg.values())
    fig = go.Figure(go.Bar(
        x=labels, y=vals, marker_color="#4F46E5",
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y} obligation(s)<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=0, r=0, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=240,
        yaxis=dict(showgrid=True, gridcolor="#F1F5F9", zeroline=False, tickfont=dict(size=11)),
        xaxis=dict(tickfont=dict(size=12, color="#0F172A")),
        showlegend=False,
    )
    return fig


def _remediation_bar(m: dict) -> go.Figure | None:
    rem_counts = m.get("rem_counts", {})
    if not rem_counts or sum(rem_counts.values()) == 0:
        return None
    cats = list(rem_counts.keys())
    vals = list(rem_counts.values())
    colors = ["#16A34A", "#2563EB", "#D97706", "#DC2626"]
    fig = go.Figure(go.Bar(
        x=cats, y=vals, marker_color=colors,
        text=vals, textposition="outside",
        hovertemplate="%{x}: %{y}<extra></extra>",
    ))
    fig.update_layout(
        margin=dict(l=0, r=0, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=220,
        yaxis=dict(showgrid=True, gridcolor="#F1F5F9", zeroline=False, tickfont=dict(size=11)),
        xaxis=dict(tickfont=dict(size=12, color="#0F172A")),
        showlegend=False,
    )
    return fig


def _card_wrap(title: str, content_fn) -> None:
    st.markdown(
        f'<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
        f'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);margin-bottom:1rem;">'
        f'<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
        f'letter-spacing:0.06em;margin-bottom:0.75rem;">{title}</div>',
        unsafe_allow_html=True,
    )
    content_fn()
    st.markdown("</div>", unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="Overview | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    initialize_database()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Compliance Overview",
        "Real-time compliance posture across all ingested regulatory obligations",
    )

    # Load data
    with st.spinner("Loading dashboard metrics…"):
        try:
            m = _load_metrics()
        except Exception as e:
            st.error(f"Could not load dashboard metrics: {e}")
            return

    # ── KPI row 1 ───────────────────────────────────────────────────────
    kpi_row([
        {"label": "Regulatory Documents", "value": m["total_docs"], "sub": "Ingested"},
        {"label": "Obligations Identified", "value": m["total_obligations"], "sub": "Extracted & verified"},
        {"label": "Compliant Obligations", "value": m["compliant"], "sub": "Full coverage", "variant": "green"},
        {"label": "Partial Coverage", "value": m["partial"], "sub": "Needs attention", "variant": "amber"},
        {"label": "Non-Compliant", "value": m["non_compliant"], "sub": "Requires action", "variant": "red"},
        {"label": "No Policy Found", "value": m["no_policy"], "sub": "No internal mapping", "variant": "red"},
    ])

    st.markdown("<div style='margin-top:0.75rem;'></div>", unsafe_allow_html=True)

    # ── KPI row 2 ───────────────────────────────────────────────────────
    kpi_row([
        {"label": "Pending Reviews", "value": m["pending_reviews"], "sub": "Awaiting officer decision", "variant": "amber"},
        {"label": "Approved Actions", "value": m["open_actions"], "sub": "Corrective plans approved"},
        {"label": "Overdue Remediation", "value": m["overdue"], "sub": "Past internal target", "variant": "red"},
        {"label": "Remediation In Progress", "value": m["in_progress_rem"], "sub": "Active work"},
        {"label": "Completed Remediation", "value": m["completed_rem"], "sub": "Closed & verified", "variant": "green"},
        {"label": "Audit Events", "value": m["total_audit_events"], "sub": "Immutable log entries"},
    ])

    divider()

    # ── Charts row ───────────────────────────────────────────────────────
    col_donut, col_sev, col_reg = st.columns([1.2, 1, 1])

    with col_donut:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
            'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">'
            '<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.5rem;">Compliance Status Distribution</div>',
            unsafe_allow_html=True,
        )
        if m["total_findings"] > 0:
            st.plotly_chart(_compliance_donut(m), use_container_width=True, config={"displayModeBar": False})
        else:
            empty_state("△", "No findings yet", "Run Gap Analysis to populate this chart.")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_sev:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
            'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">'
            '<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.5rem;">Risk Severity Distribution</div>',
            unsafe_allow_html=True,
        )
        if m["total_findings"] > 0:
            st.plotly_chart(_severity_bar(m), use_container_width=True, config={"displayModeBar": False})
        else:
            empty_state("△", "No severity data", "Run Gap Analysis first.")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_reg:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
            'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">'
            '<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.5rem;">Obligations by Regulator</div>',
            unsafe_allow_html=True,
        )
        reg_fig = _regulator_bar(m)
        if reg_fig:
            st.plotly_chart(reg_fig, use_container_width=True, config={"displayModeBar": False})
        else:
            empty_state("≡", "No obligations yet", "Upload circulars and run Obligation Analysis.")
        st.markdown("</div>", unsafe_allow_html=True)

    divider()

    # ── Remediation Progress & Recent Activity ────────────────────────────
    col_rem, col_act = st.columns([1, 1.2])
    with col_rem:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
            'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">'
            '<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.5rem;">Remediation Progress</div>',
            unsafe_allow_html=True,
        )
        rem_fig = _remediation_bar(m)
        if rem_fig:
            st.plotly_chart(rem_fig, use_container_width=True, config={"displayModeBar": False})
        else:
            empty_state("↺", "No active remediation", "Approved corrective actions will appear here.")
        st.markdown("</div>", unsafe_allow_html=True)

    with col_act:
        st.markdown(
            '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
            'padding:1.1rem 1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">'
            '<div style="font-size:0.82rem;font-weight:600;color:#1E293B;text-transform:uppercase;'
            'letter-spacing:0.06em;margin-bottom:0.5rem;">Recent Activity</div>',
            unsafe_allow_html=True,
        )
        recent = m.get("recent_activity", [])
        if recent:
            for item in recent:
                ts = item["timestamp"][:19].replace("T", " ") if item["timestamp"] else "—"
                st.markdown(
                    f'<div style="padding:0.4rem 0;border-bottom:1px solid #F1F5F9;font-size:0.82rem;">'
                    f'<span style="color:#4F46E5;font-weight:600;">{item["type"]}</span> · '
                    f'<span style="color:#0F172A;">{item["detail"]}</span> '
                    f'<span style="color:#94A3B8;font-size:0.75rem;float:right;">{ts}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
        else:
            empty_state("⊞", "No recent activity", "Document uploads and review decisions will appear here.")
        st.markdown("</div>", unsafe_allow_html=True)

    divider()

    # ── Priority attention ────────────────────────────────────────────
    section_title("Priority Attention")

    if m["critical"] > 0 or m["non_compliant"] > 0 or m["overdue"] > 0:
        attn_cols = st.columns(3)
        if m["critical"] > 0:
            with attn_cols[0]:
                notice(f"<strong>{m['critical']} critical severity finding(s)</strong> require immediate review.", kind="error")
        if m["non_compliant"] > 0:
            with attn_cols[1]:
                notice(f"<strong>{m['non_compliant']} non-compliant obligation(s)</strong> have no adequate internal policy coverage.", kind="warn")
        if m["overdue"] > 0:
            with attn_cols[2]:
                notice(f"<strong>{m['overdue']} remediation action(s)</strong> are past their internal target date.", kind="error")
    else:
        if m["total_findings"] > 0:
            notice("No critical issues detected. Continue monitoring obligations and pending reviews.", kind="success")
        else:
            empty_state("○", "No compliance findings yet", "Ingest regulatory documents and run Obligation Analysis and Gap Analysis to populate the dashboard.")


if __name__ == "__main__":
    main()
