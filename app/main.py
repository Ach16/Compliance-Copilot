"""Compliance Copilot — entry / home page."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from app.components.design_system import inject_global_css, page_header, divider, notice
from app.components.sidebar import render_sidebar
from core import get_application_status, initialize_application


def main() -> None:
    st.set_page_config(
        page_title="Compliance Copilot",
        page_icon="⚖",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    inject_global_css()
    initialize_application()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Compliance Copilot",
        "AI-powered regulatory intelligence and compliance management platform",
    )

    st.markdown(
        """
        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:1rem;margin:1.5rem 0;">
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">▤</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Regulatory Documents</div>
                <div style="font-size:0.8rem;color:#64748B;">Upload and process regulatory circulars from RBI, SEBI, IRDAI and other authorities.</div>
            </div>
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">≡</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Obligation Analysis</div>
                <div style="font-size:0.8rem;color:#64748B;">Extract and verify structured regulatory obligations from ingested documents.</div>
            </div>
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">△</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Gap Analysis</div>
                <div style="font-size:0.8rem;color:#64748B;">Identify compliance gaps, assess severity, and prioritize remediation efforts.</div>
            </div>
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">✓</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Review &amp; Approvals</div>
                <div style="font-size:0.8rem;color:#64748B;">Human-in-the-loop governance for all AI-generated findings and action plans.</div>
            </div>
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">↺</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Remediation Tracking</div>
                <div style="font-size:0.8rem;color:#64748B;">Track corrective actions, collect evidence, and verify closure.</div>
            </div>
            <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:1.25rem;box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <div style="font-size:1.5rem;margin-bottom:0.5rem;">⊞</div>
                <div style="font-weight:600;color:#0F172A;margin-bottom:0.3rem;">Audit Trail</div>
                <div style="font-size:0.8rem;color:#64748B;">Complete traceability from regulatory source to remediation outcome.</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    divider()
    notice(
        "Navigate using the sidebar to access each module. "
        "Start with <strong>Overview</strong> for the compliance dashboard, then <strong>Regulatory Documents</strong> to ingest circulars.",
    )


if __name__ == "__main__":
    main()
