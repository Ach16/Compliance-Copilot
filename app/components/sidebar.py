"""Shared sidebar component — enterprise navigation shell."""

from __future__ import annotations

import streamlit as st
from streamlit.errors import StreamlitAPIException

from core import ApplicationStatus


def _safe_page_link(page: str, *, label: str, icon: str) -> None:
    """Render a native Streamlit page_link, falling back gracefully in standalone page tests."""
    try:
        st.page_link(page, label=label, icon=icon)
    except StreamlitAPIException:
        st.markdown(
            f'<div style="padding:0.4rem 0.65rem;font-size:0.85rem;color:#CBD5E1;font-weight:500;">'
            f'{label}</div>',
            unsafe_allow_html=True,
        )


def render_sidebar(status: ApplicationStatus) -> None:
    """Render the enterprise navigation sidebar with real multipage links."""
    with st.sidebar:
        # ── Brand ──────────────────────────────────────────────────────
        st.markdown(
            """
            <div style="padding:0.75rem 0 0.4rem 0;">
                <div style="display:flex;align-items:center;gap:0.6rem;margin-bottom:0.2rem;">
                    <div style="width:32px;height:32px;background:#4F46E5;border-radius:8px;
                                display:flex;align-items:center;justify-content:center;
                                font-size:0.95rem;color:#fff;font-weight:700;flex-shrink:0;">C</div>
                    <span style="font-size:1rem;font-weight:700;color:#FFFFFF;letter-spacing:-0.01em;">
                        Compliance Copilot
                    </span>
                </div>
                <div style="font-size:0.68rem;color:#94A3B8;padding-left:2.6rem;letter-spacing:0.04em;
                            text-transform:uppercase;">
                    Regulatory Intelligence
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown('<hr style="border-color:#1e3a8a;margin:0.6rem 0;">', unsafe_allow_html=True)

        # ── Navigation groups ──────────────────────────────────────────
        _nav_group_header("Main")
        _safe_page_link("pages/1_Overview.py", label="Overview", icon=":material/dashboard:")
        _safe_page_link("pages/2_Documents.py", label="Regulatory Documents", icon=":material/description:")
        _safe_page_link("pages/3_Obligations.py", label="Obligations", icon=":material/checklist:")
        _safe_page_link("pages/7_Policy_Mapping.py", label="Policy Mapping", icon=":material/account_tree:")

        st.markdown('<hr style="border-color:#1e3a8a;margin:0.5rem 0;">', unsafe_allow_html=True)
        _nav_group_header("Analysis & Actions")
        _safe_page_link("pages/4_Gap_Analysis.py", label="Gap Analysis", icon=":material/analytics:")
        _safe_page_link("pages/8_Action_Plans.py", label="Action Plans", icon=":material/assignment:")
        _safe_page_link("pages/5_Review.py", label="Review & Approvals", icon=":material/verified:")

        st.markdown('<hr style="border-color:#1e3a8a;margin:0.5rem 0;">', unsafe_allow_html=True)
        _nav_group_header("Governance")
        _safe_page_link("pages/9_Remediation_Tracking.py", label="Remediation Tracking", icon=":material/track_changes:")
        _safe_page_link("pages/6_Traceability.py", label="Traceability & Audit", icon=":material/history:")

        # ── Bottom status ──────────────────────────────────────────────
        st.markdown('<hr style="border-color:#1e3a8a;margin:0.75rem 0 0.5rem 0;">', unsafe_allow_html=True)
        ai_ready = status.gemini_configured
        status_color = "#16A34A" if ai_ready else "#D97706"
        status_text = "Analysis Engine Active" if ai_ready else "Analysis Engine Offline"
        status_dot = "●" if ai_ready else "○"
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:0.5rem;padding:0.4rem 0.5rem;">'
            f'<span style="color:{status_color};font-size:0.6rem;">{status_dot}</span>'
            f'<span style="font-size:0.75rem;color:#CBD5E1;">{status_text}</span>'
            f'</div>'
            f'<div style="font-size:0.68rem;color:#94A3B8;padding:0.1rem 0.5rem 0.75rem 0.5rem;line-height:1.45;">'
            f'Automated analysis supports review; compliance officers retain final decision authority.'
            f'</div>',
            unsafe_allow_html=True,
        )


def _nav_group_header(label: str) -> None:
    st.markdown(
        f'<div style="font-size:0.65rem;font-weight:600;color:#94A3B8;text-transform:uppercase;'
        f'letter-spacing:0.08em;margin:0.25rem 0 0.3rem 0.35rem;">{label}</div>',
        unsafe_allow_html=True,
    )
