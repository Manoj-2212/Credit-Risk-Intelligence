"""Design tokens, the product stylesheet and the single chart theme.

Colour roles (light mode):
* ink / muted ink for text; series colours only ever mark data, never text
* one accent (primary blue) for interactive elements and the active data series
* status colours (pass / info / warning / error) are reserved for state and always
  appear with a text label, never colour alone
* risk colours (higher / similar / lower than the portfolio) always come with a shape
  and a written label, so they survive colour-vision deficiency and print
The categorical order is the validated default from the project's data-viz palette.
"""

from __future__ import annotations

import altair as alt
import streamlit as st

FONT = "Inter, 'Segoe UI', system-ui, sans-serif"

INK = "#172030"
INK_MUTED = "#566173"
INK_FAINT = "#7d8899"
SURFACE = "#ffffff"
SURFACE_ALT = "#f3f5f8"
BORDER = "#dfe3e9"
BORDER_STRONG = "#c9d0da"
GRID = "#e8ebf0"
ACCENT = "#1b64be"
NAVY = "#0f1b2d"

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEQUENTIAL_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

STATUS = {
    "pass": {"label": "Pass", "fg": "#0b6b1d", "bg": "#e8f5eb", "border": "#bfe3c6"},
    "info": {"label": "Info", "fg": "#1b4f8f", "bg": "#e9f1fc", "border": "#c4dbf6"},
    "warning": {"label": "Warning", "fg": "#7a4b00", "bg": "#fff5df", "border": "#f3d698"},
    "error": {"label": "Error", "fg": "#a12324", "bg": "#fdecec", "border": "#f4c3c3"},
    "neutral": {"label": "", "fg": INK_MUTED, "bg": SURFACE_ALT, "border": BORDER},
}

# Default rate of a segment compared with the whole Train portfolio (interval-based).
RISK = {
    "higher": {"label": "Higher than portfolio", "short": "Higher", "color": "#c62f2c", "shape": "triangle-up",
               "severity": "error"},
    "similar": {"label": "Not distinguishable", "short": "Similar", "color": "#7d8899", "shape": "circle",
                "severity": "neutral"},
    "lower": {"label": "Lower than portfolio", "short": "Lower", "color": "#18794e", "shape": "triangle-down",
              "severity": "pass"},
}

_CSS = f"""
<style>
:root {{ --cri-ink:{INK}; --cri-muted:{INK_MUTED}; --cri-faint:{INK_FAINT}; --cri-border:{BORDER};
  --cri-alt:{SURFACE_ALT}; --cri-accent:{ACCENT}; }}
.block-container {{ padding-top: 1.1rem; padding-bottom: 2.5rem; max-width: 1360px; }}
[data-testid="stHeader"] {{ background: transparent; height: 2.4rem; }}
[data-testid="stMainBlockContainer"] {{ padding-left: 2.2rem; padding-right: 2.2rem; }}
h1, h2, h3, h4 {{ letter-spacing: -0.012em; color: {INK}; }}
code {{ font-size: 0.84em; }}

/* sidebar */
[data-testid="stSidebar"] {{ border-right: 1px solid #24354f; }}
[data-testid="stSidebarNav"] {{ padding-top: 0.2rem; }}
[data-testid="stSidebarNavSeparator"] {{ border-color: #24354f; }}
[data-testid="stNavSectionHeader"] {{ text-transform: uppercase; letter-spacing: 0.08em; font-size: 0.68rem;
  font-weight: 650; color: #7f93ad !important; }}
.cri-side {{ border-top: 1px solid #24354f; padding-top: 0.9rem; margin-top: 0.4rem; font-size: 0.8rem;
  color: #a9b6c8; line-height: 1.55; }}
.cri-side .k {{ text-transform: uppercase; letter-spacing: 0.08em; font-size: 0.66rem; font-weight: 650;
  color: #7f93ad; margin-top: 0.55rem; }}
.cri-side .v {{ color: #e6ecf3; font-weight: 550; }}
.cri-side .dot {{ display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:6px;
  vertical-align: 1px; }}

/* context bar and page header */
.cri-bar {{ display:flex; align-items:center; justify-content:space-between; gap:1rem; flex-wrap:wrap;
  font-size:0.78rem; color:{INK_MUTED}; padding-bottom:0.55rem; border-bottom:1px solid {BORDER}; }}
.cri-crumb b {{ color:{INK}; font-weight:600; }}
.cri-crumb span {{ color:{INK_FAINT}; margin:0 0.35rem; }}
.cri-chips {{ display:flex; gap:0.4rem; flex-wrap:wrap; }}
.cri-chip {{ display:inline-flex; align-items:center; gap:0.35rem; border:1px solid {BORDER}; border-radius:4px;
  padding:0.12rem 0.5rem; background:{SURFACE}; white-space:nowrap; }}
.cri-chip i {{ font-style:normal; color:{INK_FAINT}; }}
.cri-chip b {{ font-weight:600; color:{INK}; }}
.cri-chip .dot {{ width:7px; height:7px; border-radius:50%; display:inline-block; }}
.cri-head {{ margin:0.9rem 0 1rem 0; }}
.cri-head h1 {{ font-size:1.6rem; font-weight:680; margin:0; padding:0; line-height:1.25; }}
.cri-head p {{ margin:0.25rem 0 0 0; color:{INK_MUTED}; font-size:0.95rem; }}

/* sections */
.cri-section {{ display:flex; align-items:baseline; justify-content:space-between; gap:1rem;
  margin:1.5rem 0 0.55rem 0; padding-bottom:0.35rem; border-bottom:1px solid {BORDER}; }}
.cri-section h3 {{ font-size:1.02rem; font-weight:650; margin:0; padding:0; }}
.cri-section .aside {{ font-size:0.78rem; color:{INK_FAINT}; }}
.cri-sub {{ font-size:0.8rem; font-weight:600; letter-spacing:0.02em; text-transform:uppercase; color:{INK_MUTED}; margin:0.4rem 0 0.5rem 0; }}
.cri-caption {{ font-size:0.84rem; color:{INK_MUTED}; margin:0 0 0.6rem 0; line-height:1.45; }}

/* KPI strip: one bordered row, cells separated by rules (not a wall of cards) */
.cri-kpis {{ display:grid; grid-template-columns:repeat(var(--n), minmax(0,1fr)); border:1px solid {BORDER};
  border-radius:8px; background:{SURFACE}; margin:0.2rem 0 0.4rem 0; }}
.cri-kpi {{ padding:0.75rem 1rem 0.8rem 1rem; border-left:1px solid {BORDER}; min-width:0; }}
.cri-kpi:first-child {{ border-left:none; }}
.cri-kpi .l {{ font-size:0.72rem; font-weight:650; letter-spacing:0.06em; text-transform:uppercase;
  color:{INK_MUTED}; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.cri-kpi .v {{ font-size:1.55rem; font-weight:650; color:{INK}; line-height:1.25; margin-top:0.2rem;
  font-variant-numeric: tabular-nums; letter-spacing:-0.01em; white-space:nowrap; }}
.cri-kpi .s {{ font-size:0.78rem; color:{INK_MUTED}; margin-top:0.1rem; font-variant-numeric: tabular-nums; }}
.cri-kpi .accent {{ display:inline-block; width:8px; height:8px; border-radius:2px; margin-right:6px;
  vertical-align:2px; }}
@media (max-width: 900px) {{ .cri-kpis {{ grid-template-columns:repeat(2, minmax(0,1fr)); }}
  .cri-kpi {{ border-left:none; border-top:1px solid {BORDER}; }} }}

/* analytical tables */
.cri-table-wrap {{ border:1px solid {BORDER}; border-radius:8px; overflow:auto; margin:0.2rem 0 0.5rem 0;
  background:{SURFACE}; }}
table.cri-table {{ width:100%; border-collapse:collapse; font-size:0.84rem; color:{INK}; }}
table.cri-table th {{ background:{SURFACE_ALT}; color:{INK_MUTED}; font-weight:650; font-size:0.72rem;
  text-transform:uppercase; letter-spacing:0.05em; text-align:left; padding:0.5rem 0.65rem;
  border-bottom:1px solid {BORDER}; white-space:nowrap; position:sticky; top:0; }}
table.cri-table td {{ padding:0.45rem 0.65rem; border-bottom:1px solid #eef1f4; vertical-align:top;
  line-height:1.4; }}
table.cri-table tr:last-child td {{ border-bottom:none; }}
table.cri-table tbody tr:hover td {{ background:#f8fafc; }}
table.cri-table .num {{ text-align:right; font-variant-numeric: tabular-nums; white-space:nowrap; }}
table.cri-table .mono {{ font-family:'Cascadia Mono', Consolas, monospace; font-size:0.78rem; }}
table.cri-table .muted {{ color:{INK_MUTED}; }}
table.cri-table .strong {{ font-weight:600; }}
table.cri-table .nowrap {{ white-space:nowrap; }}
table.cri-table .wrap {{ min-width:16rem; }}
.cri-bar-cell {{ position:relative; height:14px; min-width:150px; }}
.cri-bar-cell .track {{ position:absolute; top:6px; left:0; right:0; height:2px; background:#eef1f4; }}
.cri-bar-cell .ci {{ position:absolute; top:3px; height:8px; background:#cfe0f6; border-radius:2px; }}
.cri-bar-cell .pt {{ position:absolute; top:1px; width:3px; height:12px; border-radius:1px;
  margin-left:-1px; }}
.cri-bar-cell .ref {{ position:absolute; top:-2px; height:18px; width:0; border-left:1px dashed {INK_FAINT}; }}
.cri-share {{ display:flex; align-items:center; gap:0.5rem; justify-content:flex-end; }}
.cri-share .b {{ height:6px; background:{SEQUENTIAL_BLUE[3]}; border-radius:0 2px 2px 0; }}

/* badges, banners and states */
.cri-badge {{ display:inline-flex; align-items:center; gap:0.3rem; font-size:0.72rem; font-weight:600;
  padding:0.08rem 0.45rem; border-radius:4px; border:1px solid; line-height:1.5; white-space:nowrap; }}
.cri-banner {{ display:flex; gap:0.6rem; border:1px solid; border-radius:6px; padding:0.6rem 0.85rem;
  margin:0 0 0.9rem 0; font-size:0.86rem; line-height:1.45; }}
.cri-banner b {{ font-weight:650; }}
.cri-banner .ic {{ font-weight:700; flex:none; }}
.cri-empty {{ border:1px dashed {BORDER_STRONG}; border-radius:8px; padding:0.95rem 1.1rem; background:{SURFACE_ALT};
  margin:0.2rem 0 0.8rem 0; display:flex; gap:0.9rem; align-items:flex-start; }}
.cri-empty .body {{ display:flex; flex-direction:column; gap:0.2rem; }}
.cri-empty .ic {{ flex:none; width:28px; height:28px; border-radius:6px; background:#e3e8ef; color:{INK_MUTED};
  display:flex; align-items:center; justify-content:center; font-weight:700; font-size:0.9rem; }}
.cri-empty h4 {{ margin:0; font-size:0.93rem; font-weight:650; color:{INK}; padding:0; }}
.cri-empty p {{ margin:0; font-size:0.84rem; color:{INK_MUTED}; }}
.cri-empty code {{ font-size:0.8rem; }}
.cri-kv {{ display:grid; grid-template-columns: max-content 1fr; gap:0.3rem 1.2rem; font-size:0.84rem;
  color:{INK_MUTED}; margin:0.3rem 0 0.4rem 0; }}
.cri-kv b {{ color:{INK}; font-weight:550; word-break:break-all; }}
.cri-list {{ margin:0.2rem 0 0.6rem 1.1rem; padding:0; font-size:0.88rem; color:{INK}; line-height:1.6; }}
.cri-legend {{ display:flex; gap:1rem; flex-wrap:wrap; font-size:0.78rem; color:{INK_MUTED}; margin:0.1rem 0 0.4rem 0; }}
.cri-legend span {{ display:inline-flex; align-items:center; gap:0.35rem; }}
a.cri-link {{ color:{ACCENT}; text-decoration:none; font-weight:600; }}
a.cri-link:hover {{ text-decoration:underline; }}

/* findings and explanations */
.cri-findings {{ border:1px solid {BORDER}; border-radius:8px; padding:0.7rem 1rem 0.55rem 1rem; background:{SURFACE};
  margin:0.2rem 0 0.4rem 0; }}
.cri-findings .t {{ font-size:0.72rem; font-weight:650; letter-spacing:0.06em; text-transform:uppercase;
  color:{INK_MUTED}; margin-bottom:0.35rem; }}
.cri-findings ul {{ list-style:none; margin:0; padding:0; }}
.cri-findings li {{ display:flex; gap:0.6rem; font-size:0.88rem; line-height:1.45; padding:0.28rem 0;
  border-top:1px solid #f0f2f5; }}
.cri-findings li:first-child {{ border-top:none; }}
.cri-findings .mk {{ flex:none; width:1rem; text-align:center; font-size:0.8rem; padding-top:0.1rem; }}
.cri-findings b {{ font-weight:650; color:{INK}; }}
.cri-explain-grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(320px, 1fr)); gap:0.7rem; }}
.cri-explain {{ border:1px solid {BORDER}; border-radius:6px; padding:0.6rem 0.8rem; background:{SURFACE}; }}
.cri-explain .h {{ font-size:0.8rem; color:{INK_MUTED}; font-weight:600; margin-bottom:0.3rem; }}
.cri-explain .h b {{ color:{INK}; margin-left:0.3rem; }}
.cri-explain dl {{ margin:0; display:grid; grid-template-columns: 8.2rem 1fr; gap:0.2rem 0.6rem; font-size:0.82rem; }}
.cri-explain dt {{ color:{INK_FAINT}; font-weight:600; }}
.cri-explain dd {{ margin:0; color:{INK}; line-height:1.4; }}
.cri-note {{ font-size:0.8rem; color:{INK_MUTED}; margin:0.1rem 0 0.4rem 0; line-height:1.45; }}
.cri-mode {{ display:inline-block; font-size:0.66rem; font-weight:700; letter-spacing:0.08em; text-transform:uppercase;
  padding:0.05rem 0.4rem; border-radius:3px; background:#e9f1fc; color:#1b4f8f; margin-left:0.5rem;
  vertical-align:4px; }}

/* Streamlit widgets: quieter tabs, consistent spacing */
[data-testid="stTabs"] button[role="tab"] p {{ font-size:0.86rem; font-weight:600; }}
[data-testid="stMetric"] {{ background: {SURFACE}; }}
[data-testid="stExpander"] details summary p {{ font-size:0.88rem; font-weight:600; }}
[data-testid="stVerticalBlock"] {{ gap: 0.65rem; }}
</style>
"""


def apply_base_style() -> None:
    st.html(_CSS)


# --------------------------------------------------------------------------------
# One chart theme for every Altair chart in the product.

def _altair_theme() -> dict:
    axis = {"labelFont": FONT, "titleFont": FONT, "labelColor": INK_MUTED, "titleColor": INK_MUTED,
            "labelFontSize": 12, "titleFontSize": 12, "titleFontWeight": 600, "domainColor": BORDER_STRONG,
            "tickColor": BORDER_STRONG, "gridColor": GRID, "labelPadding": 6, "titlePadding": 10}
    return {"config": {
        "background": "transparent",
        "font": FONT,
        "view": {"stroke": None},
        "axis": axis,
        "axisX": {"grid": True},
        "axisY": {"grid": False},
        "axisBand": {"domain": False, "ticks": False, "grid": False},
        "legend": {"labelFont": FONT, "titleFont": FONT, "labelColor": INK_MUTED, "titleColor": INK_MUTED,
                   "labelFontSize": 12, "titleFontSize": 12, "titleFontWeight": 600, "orient": "top",
                   "symbolSize": 90},
        "title": {"font": FONT, "color": INK, "fontSize": 13, "fontWeight": 650, "anchor": "start"},
        "range": {"category": SERIES, "ramp": SEQUENTIAL_BLUE},
        "line": {"strokeWidth": 2},
        "point": {"size": 80, "filled": True},
        "bar": {"cornerRadiusEnd": 3},
        "text": {"font": FONT, "fontSize": 11, "color": INK},
        "rule": {"color": INK_FAINT},
    }}


@alt.theme.register("cri", enable=True)
def _registered() -> alt.theme.ThemeConfig:
    return alt.theme.ThemeConfig(_altair_theme())  # type: ignore[arg-type]


def chart(spec: alt.TopLevelMixin, *, key: str | None = None) -> None:
    """Render with the product theme (not Streamlit's), full width."""
    alt.theme.enable("cri")
    st.altair_chart(spec, theme=None, width="stretch", key=key)
