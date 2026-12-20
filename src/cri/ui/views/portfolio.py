"""Module 2: Portfolio Overview. Where is the default rate higher, and how sure are we?

Every label-based figure on this page comes from the Train partition only (the
`eda` stage refuses any other partition). Partition sizes are shown for context."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import start_page

PARTITION_LABELS = {"train": "Train", "calibration": "Calibration", "threshold": "Threshold-validation",
                    "test": "Test"}
PARTITION_JOBS = {
    "train": "Features, segment analysis, cross-validation, model choice, final fit",
    "calibration": "Choose and fit the probability calibrator",
    "threshold": "Verify the cost-based decision threshold",
    "test": "One final evaluation of everything above",
}


def compare(row: pd.Series, reference: float) -> str:
    """Segment interval against the Train average: higher, lower or not distinguishable."""
    if row["ci_low"] > reference:
        return "higher"
    if row["ci_high"] < reference:
        return "lower"
    return "similar"


def render() -> None:
    ctx, mod = start_page("portfolio_overview")
    eda_ready = ctx.stage_ready("eda") and ctx.stage_ready("features")
    kpis = segments = None
    if eda_ready:
        try:
            kpis = read_artefact(ctx, "eda/portfolio_kpis.parquet")
            segments = read_artefact(ctx, "eda/segment_rates.parquet")
        except Exception as exc:
            ui.error_state("Segment analysis", exc)
            eda_ready = False
        if kpis is None or segments is None:
            eda_ready = False

    if eda_ready:
        _train_kpis(ctx, kpis.iloc[0])
        _segment_detail(segments, float(kpis.iloc[0]["default_rate"]))
        _segment_overview(segments, float(kpis.iloc[0]["default_rate"]))
    else:
        ui.section("Default rate by segment", "Default rate by segment with Wilson intervals, computed on Train "
                                              "only.")
        missing = [k for k in ("features", "eda") if not ctx.stage_ready(k)]
        ui.empty_state("segment default rates", missing or ["eda"],
                       note="Segment analysis uses labels, so it waits until the Train partition and the clean "
                            "feature views exist.")

    _partitions(ctx)
    if eda_ready:
        _lineage(ctx)


# --------------------------------------------------------------------------------
def _train_kpis(ctx: Context, k: pd.Series) -> None:
    ui.banner("info", "Train partition only.",
              f"Every default rate on this page uses the {ui.fmt_int(k['accounts'])} Train accounts. "
              "Calibration, Threshold-validation and Test labels are not read, so later model results stay "
              "unbiased.")
    ui.kpi_strip([
        ui.Kpi("Accounts", ui.fmt_int(k["accounts"]), "Train partition"),
        ui.Kpi("Default rate", ui.fmt_pct(k["default_rate"]), f"95% CI {ui.fmt_ci(k['ci_low'], k['ci_high'])}"),
        ui.Kpi("Defaults", ui.fmt_int(k["defaults"]), "Next-month default flag"),
        ui.Kpi("Median credit limit", ui.fmt_money(k["median_limit"]),
               f"Total {ui.fmt_money(k['total_limit'])}"),
        ui.Kpi("Median utilisation", ui.fmt_pct(k["median_utilisation"]), "Latest bill ÷ limit"),
        ui.Kpi("Late in latest month", ui.fmt_pct(k["share_delayed_latest"]),
               f"Inactive all 6 months: {ui.fmt_pct(k['share_inactive_all'])}"),
    ])


def _segment_detail(seg: pd.DataFrame, reference: float) -> None:
    ui.section("Default rate by segment",
               "Each point is a segment's default rate; the bar is its 95% Wilson interval. The dashed line is the "
               "Train average. Colour and shape show whether the whole interval lies above or below it.",
               aside="Train only")
    titles = dict(zip(seg["segment"], seg["segment_title"]))
    keys = list(dict.fromkeys(seg["segment"]))
    chosen = st.segmented_control("Segment", keys, default=keys[0], format_func=titles.get,
                                  key="pf_segment", label_visibility="collapsed") or keys[0]
    data = seg[seg["segment"] == chosen].sort_values("level_order").copy()
    data["comparison"] = data.apply(compare, axis=1, reference=reference)
    data["comparison_label"] = data["comparison"].map(lambda c: theme.RISK[c]["label"])
    data["sample_note"] = data["small_sample"].map({True: "Small sample", False: ""})
    description = str(data["segment_description"].iloc[0])

    left, right = st.columns([5, 7], gap="large")
    with left:
        st.html(f'<p class="cri-caption"><b>{ui.escape(titles[chosen])}.</b> {ui.escape(description)}.</p>')
        theme.chart(_dot_whisker(data, reference), key=f"pf_chart_{chosen}")
        st.html('<div class="cri-legend">' + "".join(
            f'<span><span style="color:{r["color"]};font-size:0.95rem">'
            f'{"▲" if r["shape"] == "triangle-up" else "▼" if r["shape"] == "triangle-down" else "●"}</span>'
            f'{ui.escape(r["label"])}</span>' for r in theme.RISK.values())
            + '<span><span style="color:#7d8899">○</span>Hollow: small sample</span></div>')
    with right:
        view = data.assign(
            versus=data["comparison"].map(lambda c: (theme.RISK[c]["severity"], theme.RISK[c]["short"])),
            interval=data["default_rate"],
            ci=data.apply(lambda r: ui.fmt_ci(r["ci_low"], r["ci_high"]), axis=1),
            level_label=data.apply(lambda r: r["level"] + (" (small sample)" if r["small_sample"] else ""), axis=1),
        )
        ui.table(view, [
            ui.Col("level_label", "Segment level", "strong_nowrap"),
            ui.Col("accounts", "Accounts", "int"),
            ui.Col("share_of_accounts", "Share", "pct"),
            ui.Col("defaults", "Defaults", "int"),
            ui.Col("default_rate", "Rate", "pct"),
            ui.Col("ci", "95% CI", "muted_nowrap"),
            ui.Col("versus", "Vs average", "badge"),
        ], caption=f"Train average {ui.fmt_pct(reference)}. Small sample: fewer than 500 accounts or 30 defaults; "
                   "read its rate with care.")


def _dot_whisker(data: pd.DataFrame, reference: float) -> alt.LayerChart:
    order = data["level"].tolist()
    lo = min(float(data["ci_low"].min()), reference)
    hi = max(float(data["ci_high"].max()), reference)
    pad = 0.06 * (hi - lo or 0.1)
    x_scale = alt.Scale(domain=[max(0.0, lo - pad), min(1.0, hi + pad)], nice=False, zero=False)
    risk = theme.RISK
    color = alt.Color("comparison_label:N", legend=None,
                      scale=alt.Scale(domain=[r["label"] for r in risk.values()],
                                      range=[r["color"] for r in risk.values()]))
    shape = alt.Shape("comparison_label:N", legend=None,
                      scale=alt.Scale(domain=[r["label"] for r in risk.values()],
                                      range=[r["shape"] for r in risk.values()]))
    y = alt.Y("level:N", sort=order, title=None, axis=alt.Axis(labelLimit=220, labelFontSize=12))
    tooltip = [alt.Tooltip("level:N", title="Level"),
               alt.Tooltip("accounts:Q", title="Accounts", format=","),
               alt.Tooltip("defaults:Q", title="Defaults", format=","),
               alt.Tooltip("default_rate:Q", title="Default rate", format=".1%"),
               alt.Tooltip("ci_low:Q", title="95% CI low", format=".1%"),
               alt.Tooltip("ci_high:Q", title="95% CI high", format=".1%"),
               alt.Tooltip("comparison_label:N", title="Vs Train average"),
               alt.Tooltip("sample_note:N", title="Note")]
    base = alt.Chart(data)
    whisker = base.mark_rule(strokeWidth=2.5, strokeCap="round").encode(
        y=y, x=alt.X("ci_low:Q", scale=x_scale, title="Default rate (95% interval)",
                     axis=alt.Axis(format=".0%", tickCount=6)),
        x2="ci_high:Q", color=color, tooltip=tooltip)
    filled = base.transform_filter(~alt.datum.small_sample).mark_point(
        size=110, filled=True, stroke="#ffffff", strokeWidth=1.5, opacity=1).encode(
        y=y, x="default_rate:Q", color=color, shape=shape, tooltip=tooltip)
    hollow = base.transform_filter(alt.datum.small_sample).mark_point(
        size=110, filled=False, strokeWidth=2, opacity=1).encode(
        y=y, x="default_rate:Q", color=color, shape=shape, tooltip=tooltip)
    ref = alt.Chart(pd.DataFrame({"x": [reference], "label": [f"Train average {reference:.1%}"]}))
    rule = ref.mark_rule(strokeDash=[4, 3], color=theme.INK_FAINT, strokeWidth=1.2).encode(x="x:Q")
    label = ref.mark_text(align="left", dx=4, dy=-6, fontSize=11, color=theme.INK_MUTED).encode(
        x="x:Q", y=alt.value(0), text="label:N")
    height = max(150, 38 * len(order) + 50)
    return alt.layer(rule, whisker, filled, hollow, label).properties(height=height)


def _segment_overview(seg: pd.DataFrame, reference: float) -> None:
    ui.section("Segments at a glance",
               "The lowest- and highest-rate level of every segment. A wide spread means the segment separates "
               "risk well; it is a descriptive Train result, not a model result.")
    rows = []
    for key, g in seg.groupby("segment", sort=False):
        reliable = g[~g["small_sample"]] if (~g["small_sample"]).sum() >= 2 else g
        low = reliable.loc[reliable["default_rate"].idxmin()]
        high = reliable.loc[reliable["default_rate"].idxmax()]
        rows.append({
            "segment": g["segment_title"].iloc[0], "levels": len(g),
            "low_level": low["level"], "low_rate": low["default_rate"],
            "high_level": high["level"], "high_rate": high["default_rate"],
            "spread": f"{100 * (high['default_rate'] - low['default_rate']):.1f} pts",
            "small": int(g["small_sample"].sum()),
        })
    view = pd.DataFrame(rows).sort_values("high_rate", ascending=False)
    view["small"] = view["small"].map(lambda n: ("warning", f"{n} small") if n else ("neutral", "None"))
    ui.table(view, [
        ui.Col("segment", "Segment", "strong"),
        ui.Col("levels", "Levels", "int"),
        ui.Col("low_level", "Lowest-rate level"),
        ui.Col("low_rate", "Rate", "pct"),
        ui.Col("high_level", "Highest-rate level"),
        ui.Col("high_rate", "Rate", "pct"),
        ui.Col("spread", "Spread", "muted"),
        ui.Col("small", "Small-sample levels", "badge"),
    ], caption="Lowest and highest exclude small-sample levels when at least two other levels exist.")


def _partitions(ctx: Context) -> None:
    ui.section("Data partitions", "How the labelled data is divided. Each partition makes exactly one decision.")
    split = ctx.stage("split")
    if not split:
        ui.empty_state("partition summary", ["ingest", "split"] if not ctx.stage_ready("ingest") else ["split"])
        return
    try:
        summary = read_artefact(ctx, "split/partition_summary.parquet")
        folds = read_artefact(ctx, "split/fold_summary.parquet")
    except Exception as exc:
        ui.error_state("Partition summary", exc)
        return
    if summary is None:
        ui.empty_state("partition summary", ["split"])
        return

    view = summary.copy()
    view["partition_label"] = view["partition"].map(PARTITION_LABELS)
    view["job"] = view["partition"].map(PARTITION_JOBS)
    view["used"] = view["partition"].map(
        lambda p: ("info", "Used on this page") if p == "train" else ("neutral", "Not read"))
    left, right = st.columns([3, 1.25], gap="large")
    with left:
        ui.table(view, [
            ui.Col("partition_label", "Partition", "strong"),
            ui.Col("rows", "Rows", "int"),
            ui.Col("share", "Share", "share"),
            ui.Col("job", "Its only job", "wrap"),
            ui.Col("used", "Labels here", "badge"),
        ], caption="Default counts per partition are kept for the stratification check and are not shown for "
                   "the held-out partitions.")
    with right:
        if folds is not None and not folds.empty:
            fold_view = folds.assign(fold=(folds["cv_fold"] + 1).map(lambda f: f"Fold {f}"))
            ui.table(fold_view, [
                ui.Col("fold", "Train CV fold", "strong"),
                ui.Col("rows", "Rows", "int"),
                ui.Col("bad_rate", "Default rate", "pct"),
            ], caption="Stratification check: each fold keeps the Train default rate.")


def _lineage(ctx: Context) -> None:
    split = ctx.stage("split") or {}
    feats = ctx.stage("features") or {}
    eda = ctx.stage("eda") or {}
    with st.expander("Reproducibility record", expanded=False):
        ui.key_values({
            "Split SHA-256": split.get("sha256", ""),
            "Split seed and CV folds": f"{split.get('seed', '')} · {split.get('cv_folds', '')} folds",
            "Feature SQL SHA-256": feats.get("sql_sha256", ""),
            "Feature sets": f"S0 profile: {len(feats.get('s0', []))} · S1 profile + behaviour: "
                            f"{len(feats.get('s1', []))}",
            "Feature build": feats.get("build_id", ""),
            "Segment analysis run": eda.get("eda_id", ""),
            "Partitions read": ", ".join(eda.get("partitions", [])),
        })
        st.caption("Rebuilding from the same source file gives the same hashes. They are recorded in PostgreSQL "
                   "(meta.feature_builds, meta.eda_runs) and in the artefact manifest.")
