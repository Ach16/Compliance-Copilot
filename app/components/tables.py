"""Reusable table and placeholder status rendering components."""

from __future__ import annotations

import pandas as pd
import streamlit as st


def render_directory_status_table(directory_status: dict[str, bool]) -> None:
    """Render a structured table showing existence checks for required directories."""
    rows = [
        {
            "Directory Key": name,
            "Status": "Exists" if exists else "Missing",
        }
        for name, exists in directory_status.items()
    ]
    df = pd.DataFrame(rows)
    st.dataframe(df, width="stretch", hide_index=True)


def render_placeholder_stage_notice(
    *,
    page_title: str,
    stage_summary: str,
    planned_capabilities: list[str],
    layer_dependencies: list[str],
) -> None:
    """Render a consistent placeholder layout for modules pending future stages."""
    st.title(page_title)
    st.info(
        "This page is a foundational placeholder. Business logic, AI workflows, and database "
        "persistence will be implemented in subsequent stages."
    )
    st.markdown(f"**Role in Workflow:** {stage_summary}")

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Planned Capabilities")
        for item in planned_capabilities:
            st.markdown(f"- {item}")

    with col_right:
        st.subheader("Target Architecture Modules")
        for dep in layer_dependencies:
            st.markdown(f"- `{dep}`")
