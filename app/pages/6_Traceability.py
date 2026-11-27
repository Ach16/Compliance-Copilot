"""Traceability & Audit Trail — Full regulatory lineage and decision history."""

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
from database.db import initialize_database
from database.repositories import reviews as review_repo
from database.repositories import documents as doc_repo
from database.repositories import obligations as obl_repo
from database.repositories import findings as finding_repo
from database.repositories import actions as action_repo
from database.schemas import ReviewEntityType


def main() -> None:
    st.set_page_config(page_title="Traceability & Audit | Compliance Copilot", layout="wide", page_icon="⚖")
    inject_global_css()
    initialize_application()
    initialize_database()
    status = get_application_status()
    render_sidebar(status)

    page_header(
        "Traceability & Audit Trail",
        "Complete lineage from regulatory source clause through gap findings to remediation outcomes",
    )

    # ── Summary metrics ───────────────────────────────────────────────
    section_title("Coverage Summary")

    docs = doc_repo.get_all_documents()
    obligations = [o for doc in docs for o in obl_repo.get_obligations_by_document(doc.id)]
    findings = [f for f in finding_repo.get_findings() if f.is_current]
    actions = action_repo.get_all_actions(current_only=True)
    events = review_repo.get_all_review_events()

    cols = st.columns(5)
    cols[0].metric("Regulatory Documents", len(docs))
    cols[1].metric("Obligations Identified", len(obligations))
    cols[2].metric("Compliance Findings", len(findings))
    cols[3].metric("Corrective Actions", len(actions))
    cols[4].metric("Audit Events", len(events))

    divider()

    # ── Tabs ──────────────────────────────────────────────────────────
    tab_audit, tab_trace = st.tabs(["Audit History", "Obligation Traceability"])

    with tab_audit:
        section_title("Immutable Audit Log")
        notice(
            "Audit records are append-only and enforced by database triggers. "
            "No record can be modified or deleted after creation.",
        )

        if not events:
            empty_state("⊞", "No audit events recorded", "Review decisions on the Review & Approvals page will appear here.")
        else:
            c1, c2, c3 = st.columns(3)
            ent_filter = c1.selectbox("Entity Type", ["All"] + [e.value for e in ReviewEntityType], key="audit_ent")
            reviewer_opts = sorted({e.reviewer_id for e in events})
            rev_filter = c2.selectbox("Reviewer", ["All"] + reviewer_opts, key="audit_rev")
            dec_opts = sorted({e.decision.value for e in events})
            dec_filter = c3.selectbox("Decision", ["All"] + dec_opts, key="audit_dec")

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
            section_title("Event Detail (Most Recent 25)")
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

    with tab_trace:
        section_title("Obligation Traceability Matrix")

        if not obligations:
            empty_state("≡", "No obligations found", "Run Obligation Analysis to populate the traceability matrix.")
        else:
            # Build traceability matrix
            from database.repositories import clauses as clause_repo
            from database.repositories import policy_mappings as mapping_repo
            from database.schemas import FindingStatus

            finding_by_obl = {}
            for f in findings:
                finding_by_obl.setdefault(f.obligation_id, []).append(f)

            action_by_finding = {}
            for a in actions:
                action_by_finding.setdefault(a.finding_id, []).append(a)

            trace_rows = []
            for obl in obligations:
                clause = clause_repo.get_clause_by_id(obl.clause_id)
                doc_id = clause.document_id if clause else None
                doc = next((d for d in docs if d.id == doc_id), None)
                related_findings = finding_by_obl.get(obl.id, [])

                for f in related_findings or [None]:
                    finding_actions = action_by_finding.get(f.id, []) if f else []
                    trace_rows.append({
                        "Regulator": doc.authority.value if doc else "—",
                        "Document": (doc.title[:40] + "…" if doc and len(doc.title) > 40 else (doc.title if doc else "—")),
                        "Clause": clause.clause_number if clause and clause.clause_number else "Unnumbered",
                        "Obligation (excerpt)": obl.requirement[:80] + "…" if len(obl.requirement) > 80 else obl.requirement,
                        "Obligation Type": obl.obligation_type.value,
                        "Citation": obl.citation_status.value,
                        "Finding Status": f.status.value if f else "Not analysed",
                        "Severity": f.severity.value if f else "—",
                        "Review State": f.review_state.value if f else "—",
                        "Actions": len(finding_actions),
                    })

            if trace_rows:
                st.dataframe(pd.DataFrame(trace_rows), use_container_width=True, hide_index=True)
            else:
                empty_state("⊞", "No traceability data", "Run Gap Analysis to build the traceability matrix.")


if __name__ == "__main__":
    main()
