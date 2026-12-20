"""Design tokens and the small amount of CSS the product adds to Streamlit's theme.

Colour roles (light mode):
* ink / muted ink for text; series colours only ever mark data, never text
* one accent (primary blue) for interactive elements and the active data series
* status colours (good / warning / serious / critical) are reserved for state and
  always appear with a text label, never colour alone
The categorical order is the validated default from the project's data-viz palette.
"""

from __future__ import annotations

import streamlit as st

INK = "#1a1f26"
INK_MUTED = "#5b6573"
INK_FAINT = "#8a94a3"
SURFACE = "#ffffff"
SURFACE_ALT = "#f4f6f9"
BORDER = "#e1e5ea"
GRID = "#e9ecf0"
ACCENT = "#1b64be"

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEQUENTIAL_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

STATUS = {
    "pass": {"label": "Pass", "fg": "#0b6b1d", "bg": "#e7f5ea", "border": "#bfe3c6"},
    "info": {"label": "Info", "fg": "#1b4f8f", "bg": "#e8f1fc", "border": "#c4dbf6"},
    "warning": {"label": "Warning", "fg": "#7a4b00", "bg": "#fff5df", "border": "#f6dca4"},
    "error": {"label": "Error", "fg": "#a12324", "bg": "#fdeaea", "border": "#f4c3c3"},
    "neutral": {"label": "", "fg": INK_MUTED, "bg": SURFACE_ALT, "border": BORDER},
}

_CSS = f"""
<style>
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1320px; }}
h1, h2, h3 {{ letter-spacing: -0.01em; color: {INK}; }}
.p2-eyebrow {{ font-size: 0.78rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
  color: {INK_FAINT}; margin-bottom: 0.15rem; }}
.p2-title {{ font-size: 1.85rem; font-weight: 650; color: {INK}; line-height: 1.2; margin: 0; }}
.p2-question {{ font-size: 1.02rem; color: {INK_MUTED}; margin: 0.35rem 0 0 0; }}
.p2-header {{ border-bottom: 1px solid {BORDER}; padding-bottom: 0.9rem; margin-bottom: 1.1rem; }}
.p2-meta {{ display: flex; flex-wrap: wrap; gap: 0.4rem 1.2rem; margin-top: 0.6rem; font-size: 0.85rem;
  color: {INK_MUTED}; }}
.p2-meta b {{ color: {INK}; font-weight: 600; }}
.p2-badge {{ display: inline-block; font-size: 0.75rem; font-weight: 600; padding: 0.1rem 0.5rem;
  border-radius: 999px; border: 1px solid; line-height: 1.5; white-space: nowrap; }}
.p2-banner {{ border: 1px solid; border-left-width: 4px; border-radius: 6px; padding: 0.7rem 0.9rem;
  margin: 0 0 1rem 0; font-size: 0.92rem; line-height: 1.45; }}
.p2-banner b {{ font-weight: 650; }}
.p2-empty {{ border: 1px dashed {BORDER}; border-radius: 8px; padding: 1.1rem 1.2rem; background: {SURFACE_ALT};
  margin: 0.3rem 0 1rem 0; }}
.p2-empty h4 {{ margin: 0 0 0.35rem 0; font-size: 1rem; font-weight: 650; color: {INK}; }}
.p2-empty p {{ margin: 0.15rem 0; font-size: 0.9rem; color: {INK_MUTED}; }}
.p2-empty code {{ font-size: 0.85rem; }}
.p2-section {{ font-size: 1.08rem; font-weight: 650; color: {INK}; margin: 1.2rem 0 0.1rem 0; }}
.p2-caption {{ font-size: 0.87rem; color: {INK_MUTED}; margin: 0 0 0.6rem 0; }}
.p2-kv {{ font-size: 0.9rem; color: {INK_MUTED}; line-height: 1.7; }}
.p2-kv b {{ color: {INK}; font-weight: 600; }}
[data-testid="stMetric"] {{ background: {SURFACE}; }}
[data-testid="stMetricLabel"] p {{ font-size: 0.82rem; color: {INK_MUTED}; font-weight: 600; }}
[data-testid="stSidebarNav"] {{ padding-top: 0.25rem; }}
</style>
"""


def apply_base_style() -> None:
    st.html(_CSS)
