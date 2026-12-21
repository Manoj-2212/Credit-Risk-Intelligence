"""Chart builders. Each chart answers one question, has a readable title, axis labels,
tooltips with exact values, and colours that mean something (risk colours always come
with a shape or a written label)."""

from __future__ import annotations

import altair as alt
import pandas as pd

from cri.ui import theme

BAND_ORDER = ["Low", "Moderate", "High", "Very high"]
BAND_COLORS = ["#9dc8f7", "#338ced", "#e07b39", "#c62f2c"]


def risk_compare(rate: float, low: float, high: float, reference: float) -> str:
    if low > reference:
        return "higher"
    if high < reference:
        return "lower"
    return "similar"


def dot_whisker(data: pd.DataFrame, reference: float, *, label_col: str = "level", height_per: int = 34,
                x_title: str = "Default rate (95% range)") -> alt.LayerChart:
    """One row per group: the rate (point) and its 95% range (bar), coloured by comparison
    with the reference rate; hollow points mark small samples."""
    data = data.copy()
    data["comparison"] = [risk_compare(r, lo, hi, reference)
                          for r, lo, hi in zip(data["default_rate"], data["ci_low"], data["ci_high"])]
    data["comparison_label"] = data["comparison"].map(lambda c: theme.RISK[c]["label"])
    data["sample_note"] = data.get("small_sample", False)
    data["sample_note"] = data["sample_note"].map({True: "Small sample: read with care", False: ""})
    order = data[label_col].tolist()
    lo = min(float(data["ci_low"].min()), reference)
    hi = max(float(data["ci_high"].max()), reference)
    pad = 0.06 * (hi - lo or 0.1)
    x_scale = alt.Scale(domain=[max(0.0, lo - pad), min(1.0, hi + pad)], nice=False, zero=False)
    risk = theme.RISK
    dom = [r["label"] for r in risk.values()]
    color = alt.Color("comparison_label:N", legend=None, scale=alt.Scale(domain=dom,
                                                                         range=[r["color"] for r in risk.values()]))
    shape = alt.Shape("comparison_label:N", legend=None, scale=alt.Scale(domain=dom,
                                                                         range=[r["shape"] for r in risk.values()]))
    y = alt.Y(f"{label_col}:N", sort=order, title=None, axis=alt.Axis(labelLimit=240, labelFontSize=12))
    tooltip = [alt.Tooltip(f"{label_col}:N", title="Group"), alt.Tooltip("accounts:Q", title="Customers", format=","),
               alt.Tooltip("defaults:Q", title="Defaults", format=","),
               alt.Tooltip("default_rate:Q", title="Default rate", format=".1%"),
               alt.Tooltip("ci_low:Q", title="95% range from", format=".1%"),
               alt.Tooltip("ci_high:Q", title="95% range to", format=".1%"),
               alt.Tooltip("comparison_label:N", title="Compared with average"),
               alt.Tooltip("sample_note:N", title="Note")]
    base = alt.Chart(data)
    whisker = base.mark_rule(strokeWidth=2.5, strokeCap="round").encode(
        y=y, x=alt.X("ci_low:Q", scale=x_scale, title=x_title, axis=alt.Axis(format=".0%", tickCount=6)),
        x2="ci_high:Q", color=color, tooltip=tooltip)
    small = data["small_sample"] if "small_sample" in data else pd.Series(False, index=data.index)
    filled = alt.Chart(data[~small.astype(bool)]).mark_point(size=110, filled=True, stroke="#ffffff",
                                                             strokeWidth=1.5, opacity=1).encode(
        y=y, x="default_rate:Q", color=color, shape=shape, tooltip=tooltip)
    hollow = alt.Chart(data[small.astype(bool)]).mark_point(size=110, filled=False, strokeWidth=2, opacity=1).encode(
        y=y, x="default_rate:Q", color=color, shape=shape, tooltip=tooltip)
    ref = alt.Chart(pd.DataFrame({"x": [reference], "label": [f"Average {reference:.1%}"]}))
    rule = ref.mark_rule(strokeDash=[4, 3], color=theme.INK_FAINT, strokeWidth=1.2).encode(x="x:Q")
    label = ref.mark_text(align="left", dx=4, dy=-6, fontSize=11, color=theme.INK_MUTED).encode(
        x="x:Q", y=alt.value(0), text="label:N")
    height = max(140, height_per * len(order) + 50)
    return alt.layer(rule, whisker, filled, hollow, label).properties(height=height)


def risk_legend_html() -> str:
    from html import escape
    items = "".join(
        f'<span><span style="color:{r["color"]};font-size:0.95rem">'
        f'{"▲" if r["shape"] == "triangle-up" else "▼" if r["shape"] == "triangle-down" else "●"}</span>'
        f'{escape(r["label"])}</span>' for r in theme.RISK.values())
    return f'<div class="cri-legend">{items}<span><span style="color:#7d8899">○</span>Hollow: small sample</span></div>'


def band_bars(data: pd.DataFrame, value: str, title: str, fmt: str = ",") -> alt.Chart:
    """Bars per risk band (Low to Very high) with sequential risk colours and labels."""
    order = [b for b in BAND_ORDER if b in set(data["band"])]
    base = alt.Chart(data).encode(
        x=alt.X("band:N", sort=order, title=None, axis=alt.Axis(labelAngle=0, labelFontSize=12)),
        y=alt.Y(f"{value}:Q", title=title, axis=alt.Axis(format=fmt if fmt != "," else ",.0f", grid=True)),
        tooltip=[alt.Tooltip("band:N", title="Risk band")] + [
            alt.Tooltip(f"{c}:Q", title=t, format=f) for c, t, f in (
                ("accounts", "Customers", ","), ("share", "Share of portfolio", ".1%"),
                ("mean_pd", "Average predicted default chance", ".1%"),
                ("exposure", "Amount", ",.0f"), ("expected_defaults", "Expected defaults", ",.0f"))
            if c in data.columns])
    bars = base.mark_bar(width={"band": 0.62}, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        color=alt.Color("band:N", sort=order, legend=None,
                        scale=alt.Scale(domain=BAND_ORDER, range=BAND_COLORS)))
    text = base.mark_text(dy=-7, fontSize=11, color=theme.INK).encode(text=alt.Text(f"{value}:Q", format=fmt))
    return alt.layer(bars, text).properties(height=240)


def rate_bars(data: pd.DataFrame, label_col: str, reference: float, *, height_per: int = 28) -> alt.LayerChart:
    """Horizontal bars of default rate with 95% range, coloured by comparison with average."""
    data = data.copy()
    data["comparison"] = [risk_compare(r, lo, hi, reference)
                          for r, lo, hi in zip(data["default_rate"], data["ci_low"], data["ci_high"])]
    data["comparison_label"] = data["comparison"].map(lambda c: theme.RISK[c]["label"])
    order = data[label_col].tolist()
    dom = [r["label"] for r in theme.RISK.values()]
    rng = [r["color"] for r in theme.RISK.values()]
    y = alt.Y(f"{label_col}:N", sort=order, title=None, axis=alt.Axis(labelLimit=220))
    tooltip = [alt.Tooltip(f"{label_col}:N", title="Group"), alt.Tooltip("accounts:Q", title="Customers", format=","),
               alt.Tooltip("default_rate:Q", title="Default rate", format=".1%"),
               alt.Tooltip("ci_low:Q", title="95% range from", format=".1%"),
               alt.Tooltip("ci_high:Q", title="95% range to", format=".1%"),
               alt.Tooltip("comparison_label:N", title="Compared with average")]
    bars = alt.Chart(data).mark_bar(height={"band": 0.62}, cornerRadiusEnd=3, opacity=0.9).encode(
        y=y, x=alt.X("default_rate:Q", title="Default rate", axis=alt.Axis(format=".0%")),
        color=alt.Color("comparison_label:N", scale=alt.Scale(domain=dom, range=rng), legend=None), tooltip=tooltip)
    err = alt.Chart(data).mark_rule(color=theme.INK, strokeWidth=1.2).encode(y=y, x="ci_low:Q", x2="ci_high:Q",
                                                                            tooltip=tooltip)
    rule = alt.Chart(pd.DataFrame({"x": [reference]})).mark_rule(strokeDash=[4, 3], color=theme.INK_FAINT).encode(
        x="x:Q")
    return alt.layer(bars, err, rule).properties(height=max(120, height_per * len(order) + 40))


def line_rate(data: pd.DataFrame, x: str, y: str, *, y_title: str, x_title: str | None = None, fmt: str = ".0%",
              color: str = theme.SERIES[0], band: tuple[str, str] | None = None) -> alt.LayerChart:
    temporal = pd.api.types.is_datetime64_any_dtype(data[x])
    base = alt.Chart(data).encode(x=alt.X(f"{x}:T" if temporal else f"{x}:O", title=x_title,
                                          sort=None if temporal else data[x].tolist(),
                                          axis=alt.Axis(labelAngle=0, format="%b %Y") if temporal
                                          else alt.Axis(labelAngle=0)))
    layers = []
    if band:
        layers.append(base.mark_area(opacity=0.18, color=color).encode(y=alt.Y(f"{band[0]}:Q"), y2=f"{band[1]}:Q"))
    tip = [alt.Tooltip(f"{x}", title="Period"), alt.Tooltip(f"{y}:Q", title=y_title, format=fmt)]
    layers.append(base.mark_line(color=color, strokeWidth=2).encode(
        y=alt.Y(f"{y}:Q", title=y_title, axis=alt.Axis(format=fmt, grid=True)), tooltip=tip))
    layers.append(base.mark_point(color=color, filled=True, size=50).encode(y=f"{y}:Q", tooltip=tip))
    return alt.layer(*layers).properties(height=240)


def contribution_bars(data: pd.DataFrame, *, value: str = "value", label: str = "label",
                      title: str = "Effect on predicted risk") -> alt.LayerChart:
    """Positive values push risk up (risk colour, ▲), negative push it down (good colour, ▼)."""
    data = data.copy()
    data["direction"] = data[value].map(lambda v: "Increases risk" if v > 0 else "Reduces risk")
    order = data[label].tolist()
    color = alt.Color("direction:N", scale=alt.Scale(domain=["Increases risk", "Reduces risk"],
                                                     range=[theme.RISK["higher"]["color"],
                                                            theme.RISK["lower"]["color"]]),
                      legend=alt.Legend(title=None, orient="top"))
    tip = [alt.Tooltip(f"{label}:N", title="Factor"), alt.Tooltip("shown:N", title="This customer"),
           alt.Tooltip("direction:N", title="Effect"), alt.Tooltip(f"{value}:Q", title="Size (log-odds)", format="+.3f")]
    bars = alt.Chart(data).mark_bar(height={"band": 0.6}, cornerRadiusEnd=3).encode(
        y=alt.Y(f"{label}:N", sort=order, title=None, axis=alt.Axis(labelLimit=260)),
        x=alt.X(f"{value}:Q", title=title, axis=alt.Axis(grid=True)), color=color, tooltip=tip)
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=theme.INK_FAINT).encode(x="x:Q")
    return alt.layer(bars, zero).properties(height=max(160, 28 * len(order) + 50))


def roc_chart(curves: pd.DataFrame, names: dict[str, str]) -> alt.LayerChart:
    data = curves[curves["curve"] == "roc"].assign(model_name=lambda d: d["model"].map(names))
    diag = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 3],
                                                                          color=theme.INK_FAINT).encode(x="x:Q", y="y:Q")
    lines = alt.Chart(data).mark_line(strokeWidth=2).encode(
        x=alt.X("x:Q", title="Good customers flagged (false positive rate)", axis=alt.Axis(format=".0%")),
        y=alt.Y("y:Q", title="Defaults caught (true positive rate)", axis=alt.Axis(format=".0%", grid=True)),
        color=alt.Color("model_name:N", title=None, scale=alt.Scale(range=theme.SERIES[:3])),
        tooltip=[alt.Tooltip("model_name:N", title="Model"), alt.Tooltip("x:Q", title="FPR", format=".1%"),
                 alt.Tooltip("y:Q", title="TPR", format=".1%")])
    return alt.layer(diag, lines).properties(height=300)


def reliability_chart(rel: pd.DataFrame, names: dict[str, str]) -> alt.LayerChart:
    data = rel.assign(model_name=lambda d: d["model"].map(names))
    top = float(max(data["observed"].max(), data["mean_predicted"].max(), data["ci_high"].max())) * 1.05
    diag = alt.Chart(pd.DataFrame({"x": [0, top], "y": [0, top]})).mark_line(
        strokeDash=[4, 3], color=theme.INK_FAINT).encode(x="x:Q", y="y:Q")
    enc = dict(x=alt.X("mean_predicted:Q", title="Predicted default rate", axis=alt.Axis(format=".0%"),
                       scale=alt.Scale(domain=[0, top])),
               color=alt.Color("model_name:N", title=None, scale=alt.Scale(range=theme.SERIES[:3])))
    tip = [alt.Tooltip("model_name:N", title="Model"), alt.Tooltip("accounts:Q", title="Customers", format=","),
           alt.Tooltip("mean_predicted:Q", title="Predicted", format=".1%"),
           alt.Tooltip("observed:Q", title="Actual", format=".1%"),
           alt.Tooltip("ci_low:Q", title="Actual, 95% from", format=".1%"),
           alt.Tooltip("ci_high:Q", title="Actual, 95% to", format=".1%")]
    err = alt.Chart(data).mark_rule(strokeWidth=1.5, opacity=0.6).encode(
        y=alt.Y("ci_low:Q", title="Actual default rate", axis=alt.Axis(format=".0%", grid=True),
                scale=alt.Scale(domain=[0, top])), y2="ci_high:Q", tooltip=tip, **enc)
    pts = alt.Chart(data).mark_line(point=alt.OverlayMarkDef(filled=True, size=60), strokeWidth=1.5).encode(
        y="observed:Q", tooltip=tip, **enc)
    return alt.layer(diag, err, pts).properties(height=300)


def cost_curve(curve: pd.DataFrame, limit: float, y: str = "cost_per_1000",
               y_title: str = "Expected cost per 1,000 customers") -> alt.LayerChart:
    line = alt.Chart(curve).mark_line(strokeWidth=2, color=theme.SERIES[0]).encode(
        x=alt.X("limit:Q", title="Risk limit (predicted default chance)", axis=alt.Axis(format=".0%")),
        y=alt.Y(f"{y}:Q", title=y_title, axis=alt.Axis(grid=True)),
        tooltip=[alt.Tooltip("limit:Q", title="Limit", format=".0%"), alt.Tooltip(f"{y}:Q", title=y_title,
                                                                                    format=",.1f")])
    rule = alt.Chart(pd.DataFrame({"x": [limit]})).mark_rule(color=theme.RISK["higher"]["color"],
                                                              strokeWidth=1.5).encode(x="x:Q")
    return alt.layer(line, rule).properties(height=260)
