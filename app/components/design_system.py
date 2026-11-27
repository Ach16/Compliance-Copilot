"""
Centralized design system for Compliance Copilot.
All CSS, color tokens, badge helpers, and card utilities live here.
No page should define its own CSS.
"""

from __future__ import annotations

import streamlit as st


# ---------------------------------------------------------------------------
# Color tokens
# ---------------------------------------------------------------------------
COLORS = {
    "primary": "#172554",
    "secondary": "#475569",
    "accent": "#4F46E5",
    "bg": "#F8FAFC",
    "card": "#FFFFFF",
    "text_primary": "#0F172A",
    "text_secondary": "#64748B",
    "border": "#E2E8F0",
    # Semantic
    "green": "#16A34A",
    "green_bg": "#F0FDF4",
    "amber": "#D97706",
    "amber_bg": "#FFFBEB",
    "red": "#DC2626",
    "red_bg": "#FEF2F2",
    "blue": "#2563EB",
    "blue_bg": "#EFF6FF",
    "grey": "#64748B",
    "grey_bg": "#F1F5F9",
}

# ---------------------------------------------------------------------------
# Badge colour mapping helpers
# ---------------------------------------------------------------------------
_STATUS_BADGE_MAP: dict[str, tuple[str, str]] = {
    # Finding / compliance status
    "compliant": (COLORS["green"], COLORS["green_bg"]),
    "non_compliant": (COLORS["red"], COLORS["red_bg"]),
    "non-compliant": (COLORS["red"], COLORS["red_bg"]),
    "partial": (COLORS["amber"], COLORS["amber_bg"]),
    "no_policy": (COLORS["red"], COLORS["red_bg"]),
    "no policy": (COLORS["red"], COLORS["red_bg"]),
    "manual_check": (COLORS["amber"], COLORS["amber_bg"]),
    "manual check": (COLORS["amber"], COLORS["amber_bg"]),
    "not_applicable": (COLORS["grey"], COLORS["grey_bg"]),
    "not applicable": (COLORS["grey"], COLORS["grey_bg"]),
    # Severity
    "critical": (COLORS["red"], COLORS["red_bg"]),
    "high": ("#EA580C", "#FFF7ED"),
    "medium": (COLORS["amber"], COLORS["amber_bg"]),
    "low": (COLORS["green"], COLORS["green_bg"]),
    # Review / workflow states
    "approved": (COLORS["green"], COLORS["green_bg"]),
    "rejected": (COLORS["red"], COLORS["red_bg"]),
    "pending": (COLORS["amber"], COLORS["amber_bg"]),
    "pending_review": (COLORS["amber"], COLORS["amber_bg"]),
    "in_review": (COLORS["blue"], COLORS["blue_bg"]),
    "in review": (COLORS["blue"], COLORS["blue_bg"]),
    "requires_reanalysis": ("#7C3AED", "#F5F3FF"),
    "revision_requested": (COLORS["amber"], COLORS["amber_bg"]),
    # Remediation
    "not_started": (COLORS["grey"], COLORS["grey_bg"]),
    "not started": (COLORS["grey"], COLORS["grey_bg"]),
    "in_progress": (COLORS["blue"], COLORS["blue_bg"]),
    "in progress": (COLORS["blue"], COLORS["blue_bg"]),
    "blocked": (COLORS["red"], COLORS["red_bg"]),
    "completed": (COLORS["green"], COLORS["green_bg"]),
    "pending_evidence": (COLORS["amber"], COLORS["amber_bg"]),
    "evidence_submitted": (COLORS["blue"], COLORS["blue_bg"]),
    "verification_in_progress": (COLORS["blue"], COLORS["blue_bg"]),
    "rework_required": (COLORS["red"], COLORS["red_bg"]),
    # Citation
    "exact_match": (COLORS["green"], COLORS["green_bg"]),
    "probable_match": (COLORS["amber"], COLORS["amber_bg"]),
    "unverified": (COLORS["amber"], COLORS["amber_bg"]),
    "missing_citation": (COLORS["red"], COLORS["red_bg"]),
    # Coverage
    "full_coverage": (COLORS["green"], COLORS["green_bg"]),
    "partial_coverage": (COLORS["amber"], COLORS["amber_bg"]),
    "no_coverage": (COLORS["red"], COLORS["red_bg"]),
    "unclear": (COLORS["grey"], COLORS["grey_bg"]),
    # Document processing
    "success": (COLORS["green"], COLORS["green_bg"]),
    "duplicate": (COLORS["blue"], COLORS["blue_bg"]),
    "failed": (COLORS["red"], COLORS["red_bg"]),
    "ocr_required": (COLORS["amber"], COLORS["amber_bg"]),
    "processing": (COLORS["blue"], COLORS["blue_bg"]),
    # Evidence
    "accepted": (COLORS["green"], COLORS["green_bg"]),
    "submitted": (COLORS["blue"], COLORS["blue_bg"]),
    "under_review": (COLORS["blue"], COLORS["blue_bg"]),
    "additional_evidence_required": (COLORS["amber"], COLORS["amber_bg"]),
}


def status_badge(label: str) -> str:
    """Return an inline HTML badge for a status value."""
    key = label.lower().replace(" ", "_")
    color, bg = _STATUS_BADGE_MAP.get(key, (COLORS["grey"], COLORS["grey_bg"]))
    display = label.replace("_", " ").title()
    return (
        f'<span style="background:{bg};color:{color};padding:2px 10px;'
        f'border-radius:9999px;font-size:0.75rem;font-weight:600;'
        f'white-space:nowrap;">{display}</span>'
    )


# ---------------------------------------------------------------------------
# Shared global CSS — called once per page via inject_global_css()
# ---------------------------------------------------------------------------
_GLOBAL_CSS = """
<style>
/* ── Font & crisp rendering ──────────────────────────────────────────── */
html, body, .stApp {
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif !important;
    color: #0F172A !important;
    background-color: #F8FAFC !important;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
    text-rendering: optimizeLegibility;
}

/* Force sharp dark text across main content area */
.main .block-container,
.main [data-testid="stMarkdownContainer"],
.main [data-testid="stMarkdownContainer"] p,
.main [data-testid="stMarkdownContainer"] li,
.main [data-testid="stMarkdownContainer"] span,
.main [data-testid="stWidgetLabel"],
.main [data-testid="stWidgetLabel"] p,
.main label {
    color: #0F172A !important;
}
.main [data-testid="stCaptionContainer"],
.main [data-testid="stCaptionContainer"] p {
    color: #334155 !important;
    font-weight: 500 !important;
}

/* ── Hide default Streamlit chrome ───────────────────────────────────── */
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
header { visibility: hidden; }
[data-testid="stSidebarNav"] { display: none !important; }

/* ── Sidebar page links ──────────────────────────────────────────────── */
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {
    border-radius: 8px !important;
    padding: 0.45rem 0.65rem !important;
    margin-bottom: 2px !important;
    transition: background-color 0.15s ease !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {
    background-color: rgba(255, 255, 255, 0.08) !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p {
    color: #CBD5E1 !important;
    font-size: 0.85rem !important;
    font-weight: 500 !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] {
    background-color: rgba(79, 70, 229, 0.35) !important;
    border-left: 3px solid #818CF8 !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] p {
    color: #FFFFFF !important;
    font-weight: 600 !important;
}

/* ── Sidebar ─────────────────────────────────────────────────────────── */
[data-testid="stSidebar"] {
    background-color: #172554 !important;
    border-right: 1px solid #1e3a8a;
}
[data-testid="stSidebar"] * {
    color: #CBD5E1 !important;
}
[data-testid="stSidebar"] a {
    color: #93C5FD !important;
}
[data-testid="stSidebar"] .stMarkdown h1,
[data-testid="stSidebar"] .stMarkdown h2,
[data-testid="stSidebar"] .stMarkdown h3 {
    color: #FFFFFF !important;
}
[data-testid="stSidebar"] hr {
    border-color: #1e3a8a !important;
    margin: 0.6rem 0;
}
[data-testid="stSidebar"] .stSelectbox label,
[data-testid="stSidebar"] .stTextInput label {
    color: #94A3B8 !important;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
}

/* ── Main content area ───────────────────────────────────────────────── */
.main .block-container {
    padding: 1.5rem 2rem 2rem 2rem;
    max-width: 1400px;
}

/* ── Page header style ───────────────────────────────────────────────── */
.cc-page-header {
    padding: 1.25rem 0 1rem 0;
    border-bottom: 2px solid #E2E8F0;
    margin-bottom: 1.5rem;
}
.cc-page-title {
    font-size: 1.5rem;
    font-weight: 700;
    color: #000000;
    margin: 0;
    line-height: 1.3;
}
.cc-page-subtitle {
    font-size: 0.9rem;
    color: #334155;
    font-weight: 400;
    margin: 0.25rem 0 0 0;
    line-height: 1.5;
}

/* ── KPI / metric cards ──────────────────────────────────────────────── */
.cc-metric-card {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 12px;
    padding: 1.1rem 1.25rem;
    min-height: 90px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.05);
    transition: box-shadow 0.15s;
}
.cc-metric-card:hover {
    box-shadow: 0 4px 12px rgba(0,0,0,0.08);
}
.cc-metric-label {
    font-size: 0.74rem;
    font-weight: 700;
    color: #334155;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 0.4rem;
}
.cc-metric-value {
    font-size: 2rem;
    font-weight: 700;
    color: #000000;
    line-height: 1;
}
.cc-metric-sub {
    font-size: 0.78rem;
    color: #475569;
    font-weight: 500;
    margin-top: 0.35rem;
}
.cc-metric-accent .cc-metric-value { color: #4F46E5; }
.cc-metric-green  .cc-metric-value { color: #16A34A; }
.cc-metric-red    .cc-metric-value { color: #DC2626; }
.cc-metric-amber  .cc-metric-value { color: #D97706; }

/* ── Section card wrapper ────────────────────────────────────────────── */
.cc-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 1.25rem 1.5rem;
    margin-bottom: 1.25rem;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
}
.cc-card-title {
    font-size: 0.95rem;
    font-weight: 600;
    color: #0F172A;
    margin-bottom: 0.75rem;
    padding-bottom: 0.6rem;
    border-bottom: 1px solid #F1F5F9;
}

/* ── Section headers ─────────────────────────────────────────────────── */
.cc-section-title {
    font-size: 1.0rem;
    font-weight: 600;
    color: #172554;
    margin: 1.25rem 0 0.75rem 0;
    padding-bottom: 0.4rem;
    border-bottom: 2px solid #E2E8F0;
}

/* ── Divider ─────────────────────────────────────────────────────────── */
.cc-divider {
    border: none;
    border-top: 1px solid #E2E8F0;
    margin: 1.25rem 0;
}

/* ── Empty state ─────────────────────────────────────────────────────── */
.cc-empty-state {
    text-align: center;
    padding: 2.5rem 1.5rem;
    color: #334155;
}
.cc-empty-state-icon {
    font-size: 2.25rem;
    margin-bottom: 0.65rem;
    color: #475569;
}
.cc-empty-state-title {
    font-size: 1rem;
    font-weight: 600;
    color: #0F172A;
    margin-bottom: 0.35rem;
}
.cc-empty-state-body {
    font-size: 0.875rem;
    color: #334155;
}

/* ── Notice banner ───────────────────────────────────────────────────── */
.cc-notice {
    background: #EFF6FF;
    border: 1px solid #BFDBFE;
    border-left: 4px solid #2563EB;
    border-radius: 8px;
    padding: 0.75rem 1rem;
    font-size: 0.85rem;
    color: #1E40AF;
    margin-bottom: 1rem;
}
.cc-notice-warn {
    background: #FFFBEB;
    border-color: #FDE68A;
    border-left-color: #D97706;
    color: #92400E;
}
.cc-notice-error {
    background: #FEF2F2;
    border-color: #FECACA;
    border-left-color: #DC2626;
    color: #991B1B;
}
.cc-notice-success {
    background: #F0FDF4;
    border-color: #BBF7D0;
    border-left-color: #16A34A;
    color: #14532D;
}

/* ── Tables ──────────────────────────────────────────────────────────── */
[data-testid="stDataFrame"] {
    border: 1px solid #E2E8F0 !important;
    border-radius: 10px !important;
    overflow: hidden;
}

/* ── Buttons ─────────────────────────────────────────────────────────── */
.stButton > button {
    border-radius: 8px !important;
    font-weight: 500 !important;
    font-size: 0.875rem !important;
    transition: all 0.15s !important;
}
.stButton > button[kind="primary"] {
    background: #4F46E5 !important;
    border-color: #4F46E5 !important;
    color: #FFFFFF !important;
}
.stButton > button[kind="primary"]:hover {
    background: #4338CA !important;
    border-color: #4338CA !important;
}

/* ── Form inputs ─────────────────────────────────────────────────────── */
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stSelectbox"] > div {
    border-radius: 8px !important;
    border-color: #E2E8F0 !important;
    font-size: 0.875rem !important;
}
[data-testid="stTextInput"] input:focus,
[data-testid="stTextArea"] textarea:focus {
    border-color: #4F46E5 !important;
    box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.1) !important;
}

/* ── Tabs ────────────────────────────────────────────────────────────── */
[data-testid="stTabs"] [role="tab"] {
    font-size: 0.85rem !important;
    font-weight: 500 !important;
    color: #64748B !important;
    border-radius: 8px 8px 0 0 !important;
    padding: 0.5rem 1rem !important;
}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] {
    color: #4F46E5 !important;
    border-bottom: 2px solid #4F46E5 !important;
    font-weight: 600 !important;
}

/* ── Expanders ───────────────────────────────────────────────────────── */
[data-testid="stExpander"] {
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
}
[data-testid="stExpander"] summary {
    font-weight: 500 !important;
    font-size: 0.875rem !important;
}

/* ── Metrics (native st.metric) ──────────────────────────────────────── */
[data-testid="metric-container"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 0.9rem 1rem !important;
}
[data-testid="stMetricLabel"] {
    font-size: 0.74rem !important;
    color: #334155 !important;
    font-weight: 700 !important;
    text-transform: uppercase;
    letter-spacing: 0.05em;
}
[data-testid="stMetricValue"] {
    font-size: 1.6rem !important;
    font-weight: 700 !important;
    color: #000000 !important;
}

/* ── Spinner ─────────────────────────────────────────────────────────── */
[data-testid="stSpinner"] p {
    color: #64748B !important;
    font-size: 0.875rem !important;
}

/* ── Alerts ──────────────────────────────────────────────────────────── */
[data-testid="stAlert"] {
    border-radius: 8px !important;
    font-size: 0.875rem !important;
}

/* ── Upload area ─────────────────────────────────────────────────────── */
[data-testid="stFileUploader"] {
    border: 2px dashed #CBD5E1 !important;
    border-radius: 10px !important;
    padding: 1.5rem !important;
    background: #F8FAFC !important;
    transition: border-color 0.2s;
}
[data-testid="stFileUploader"]:hover {
    border-color: #4F46E5 !important;
}

/* ── Scrollbar ───────────────────────────────────────────────────────── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: #F1F5F9; }
::-webkit-scrollbar-thumb { background: #CBD5E1; border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: #94A3B8; }
</style>
"""


def inject_global_css() -> None:
    """Inject the shared design-system CSS. Call once at the top of every page."""
    st.markdown(_GLOBAL_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------

def page_header(title: str, subtitle: str = "", breadcrumb: str = "Compliance Copilot") -> None:
    """Render a consistent page header with breadcrumb, title, and optional subtitle."""
    sub_html = f'<p class="cc-page-subtitle">{subtitle}</p>' if subtitle else ""
    crumb_html = (
        f'<div style="font-size:0.75rem;color:#64748B;font-weight:500;margin-bottom:0.35rem;">'
        f'{breadcrumb} &nbsp;/&nbsp; <span style="color:#4F46E5;">{title}</span></div>'
    )
    st.markdown(
        f'<div class="cc-page-header">'
        f'{crumb_html}'
        f'<h1 class="cc-page-title">{title}</h1>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def section_title(text: str) -> None:
    """Render a styled section heading."""
    st.markdown(f'<p class="cc-section-title">{text}</p>', unsafe_allow_html=True)


def card_start(title: str = "") -> None:
    """Begin a card container. Must be paired with card_end()."""
    title_html = f'<div class="cc-card-title">{title}</div>' if title else ""
    st.markdown(f'<div class="cc-card">{title_html}', unsafe_allow_html=True)


def card_end() -> None:
    st.markdown("</div>", unsafe_allow_html=True)


def empty_state(icon: str, title: str, body: str = "") -> None:
    """Render a professional empty-state block."""
    body_html = f'<p class="cc-empty-state-body">{body}</p>' if body else ""
    st.markdown(
        f'<div class="cc-empty-state">'
        f'<div class="cc-empty-state-icon">{icon}</div>'
        f'<div class="cc-empty-state-title">{title}</div>'
        f'{body_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def notice(text: str, kind: str = "info") -> None:
    """Render a styled notice banner. kind: info | warn | error | success."""
    cls_map = {"warn": "cc-notice-warn", "error": "cc-notice-error", "success": "cc-notice-success"}
    extra = cls_map.get(kind, "")
    st.markdown(
        f'<div class="cc-notice {extra}">{text}</div>',
        unsafe_allow_html=True,
    )


def divider() -> None:
    st.markdown('<hr class="cc-divider">', unsafe_allow_html=True)


def kpi_row(metrics: list[dict]) -> None:
    """
    Render a row of styled KPI cards.

    Each dict: { "label": str, "value": str|int, "sub": str (opt), "variant": str (opt) }
    variant: accent | green | red | amber
    """
    cols = st.columns(len(metrics))
    for col, m in zip(cols, metrics):
        variant = m.get("variant", "")
        variant_class = f"cc-metric-{variant}" if variant else ""
        col.markdown(
            f'<div class="cc-metric-card {variant_class}">'
            f'<div class="cc-metric-label">{m["label"]}</div>'
            f'<div class="cc-metric-value">{m["value"]}</div>'
            f'{"<div class=cc-metric-sub>" + m["sub"] + "</div>" if m.get("sub") else ""}'
            f'</div>',
            unsafe_allow_html=True,
        )
