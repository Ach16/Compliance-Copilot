"""Reusable KPI and status metric components for Streamlit views."""

from __future__ import annotations

import streamlit as st

from core import ApplicationStatus


def render_status_metrics(status: ApplicationStatus) -> None:
    """Display foundational environment readiness metrics."""
    ready_count = sum(1 for exists in status.directory_status.values() if exists)
    total_dirs = len(status.directory_status)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Architecture Stage", "Step 1: Foundation")
    col2.metric("Required Directories", f"{ready_count}/{total_dirs}")
    col3.metric("Gemini API Key", "Configured" if status.gemini_configured else "Not Set")
    col4.metric("LLM Model", status.gemini_model)
