"""Statistical Analysis (Analyst tools).

Spearman correlations, distributions by outcome, association tests and IQR outliers, all
on the analysis sample (Train partition) only.
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import needs, start_page

DIVERGING = ["#c62f2c", "#e9a39b", "#eef0f3", "#9dc8f7", "#1757ac"]


def render() -> None:
    ctx, _ = start_page("statistics")
    if needs(ctx, "statistical analysis", ["analysis"]):
        return
    ui.banner("info", "Correlation is not causation.",
              "Every figure here describes how values move together in the analysis sample. None of them shows "
              "that one characteristic causes another, or causes default.")
    tabs = st.tabs(["Correlations", "Distributions by outcome", "Association tests", "Outliers"])
    with tabs[0]:
        _correlations(ctx)
    with tabs[1]:
        _distributions(ctx)
    with tabs[2]:
        _tests(ctx)
    with tabs[3]:
        _outliers(ctx)


def _correlations(ctx: Context) -> None:
    corr = read_artefact(ctx, "analysis/correlations.parquet")
    if corr is None or corr.empty:
        ui.note("No correlations were saved.")
        return
    label = {f.name: f.label for f in ctx.ds.features}
    label["target"] = f"Outcome ({ctx.ds.outcome_label})"
    with_target = corr[(corr["b"] == "target") & (corr["a"] != "target")].dropna(subset=["rho"]).copy()
    with_target["abs"] = with_target["rho"].abs()
    with_target = with_target.sort_values("abs", ascending=False)
    n = st.slider("Characteristics shown (strongest link with the outcome first)", 5,
                  max(5, len(with_target)), min(14, max(5, len(with_target))), key="st_n")
    keep = with_target["a"].head(n).tolist() + ["target"]
    sub = corr[corr["a"].isin(keep) & corr["b"].isin(keep)].copy()
    sub["la"], sub["lb"] = sub["a"].map(label), sub["b"].map(label)
    order = [label[k] for k in keep]
    ui.section("Spearman rank correlation", "Rank-based, so it captures any steadily rising or falling relationship "
                                            "and is not distorted by extreme values. −1 to +1; 0 means no monotonic "
                                            "link.")
    left, right = st.columns([3, 2], gap="large")
    with left:
        heat = alt.Chart(sub).mark_rect(stroke="#ffffff", strokeWidth=1).encode(
            x=alt.X("la:N", sort=order, title=None, axis=alt.Axis(labelAngle=-40, labelLimit=160)),
            y=alt.Y("lb:N", sort=order, title=None, axis=alt.Axis(labelLimit=200)),
            color=alt.Color("rho:Q", title="ρ", scale=alt.Scale(domain=[-1, -0.5, 0, 0.5, 1], range=DIVERGING)),
            tooltip=[alt.Tooltip("la:N", title="A"), alt.Tooltip("lb:N", title="B"),
                     alt.Tooltip("rho:Q", title="Spearman ρ", format="+.3f")])
        text = alt.Chart(sub[sub["rho"].abs() >= 0.5]).mark_text(fontSize=9).encode(
            x=alt.X("la:N", sort=order), y=alt.Y("lb:N", sort=order), text=alt.Text("rho:Q", format=".1f"),
            color=alt.condition("abs(datum.rho) > 0.75", alt.value("#ffffff"), alt.value(theme.INK)))
        theme.chart(alt.layer(heat, text).properties(height=alt.Step(26)), key="st_heat")
    with right:
        st.html('<div class="cri-sub">Link with the outcome</div>')
        t = with_target.head(n).assign(label=lambda d: d["a"].map(label))
        bars = alt.Chart(t).mark_bar(height={"band": 0.6}, cornerRadiusEnd=3).encode(
            y=alt.Y("label:N", sort=t["label"].tolist(), title=None, axis=alt.Axis(labelLimit=220)),
            x=alt.X("rho:Q", title="Spearman ρ with outcome", axis=alt.Axis(grid=True)),
            color=alt.condition("datum.rho > 0", alt.value(theme.RISK["higher"]["color"]),
                                alt.value(theme.RISK["lower"]["color"])),
            tooltip=[alt.Tooltip("label:N", title="Characteristic"), alt.Tooltip("rho:Q", format="+.3f")])
        theme.chart(bars.properties(height=max(200, 24 * len(t) + 40)), key="st_target")
        ui.note("Red: higher values go with more defaults. Green: with fewer.")
    pairs = corr[(corr["a"] < corr["b"]) & (corr["a"] != "target") & (corr["b"] != "target")
                 & (corr["rho"].abs() >= 0.8)].copy()
    st.html('<div class="cri-sub">Near-duplicate characteristics (|ρ| ≥ 0.8)</div>')
    if pairs.empty:
        ui.note("No pair of characteristics is this closely related.")
    else:
        pairs = pairs.assign(A=pairs["a"].map(label), B=pairs["b"].map(label)).sort_values(
            "rho", key=lambda s: s.abs(), ascending=False)
        st.dataframe(pairs[["A", "B", "rho"]].rename(columns={"rho": "Spearman ρ"}), hide_index=True,
                     width="stretch", height=min(300, 38 + 35 * len(pairs)),
                     column_config={"Spearman ρ": st.column_config.NumberColumn(format="%+.3f")})
        ui.note(f"{len(pairs)} pairs carry largely the same information. Logistic regression coefficients for such "
                "pairs are unstable individually (their sum is stable); tree models and the scorecard's "
                "selection are less affected.")


def _distributions(ctx: Context) -> None:
    dist = read_artefact(ctx, "analysis/distributions.parquet")
    if dist is None or dist.empty:
        ui.note("No numeric distributions were saved.")
        return
    feats = list(dict.fromkeys(dist["feature"]))
    pick = st.selectbox("Characteristic", feats, format_func=ctx.ds.label_of, key="st_dist")
    d = dist[dist["feature"] == pick].copy()
    d["mid"] = (d["bin_start"] + d["bin_end"]) / 2
    ui.section(f"{ctx.ds.label_of(pick)}: defaulters against the rest",
               "Share of each outcome group in each range (each group sums to 100%), between the 1st and 99th "
               "percentiles. Where the shapes differ, the characteristic helps separate the groups.")
    chart = alt.Chart(d).mark_area(opacity=0.35, interpolate="step-after", line={"strokeWidth": 2}).encode(
        x=alt.X("bin_start:Q", title=ctx.ds.label_of(pick)),
        y=alt.Y("share:Q", stack=None, title="Share of group", axis=alt.Axis(format=".0%", grid=True)),
        color=alt.Color("outcome:N", title=None, scale=alt.Scale(domain=["Did not default", "Defaulted"],
                                                                 range=[theme.SERIES[0], theme.SERIES[1]]),
                        legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("outcome:N", title="Group"), alt.Tooltip("bin_start:Q", title="From", format=",.2f"),
                 alt.Tooltip("bin_end:Q", title="To", format=",.2f"), alt.Tooltip("count:Q", format=","),
                 alt.Tooltip("share:Q", title="Share", format=".1%")])
    theme.chart(chart.properties(height=280), key=f"st_dist_{pick}")


def _tests(ctx: Context) -> None:
    f = read_artefact(ctx, "analysis/factors.parquet")
    if f is None:
        return
    ui.section("Association tests", "Mann-Whitney U for numeric characteristics (do defaulters tend to have higher "
                                    "or lower values?) and chi-square for categories (does the default rate differ "
                                    "between levels?).")
    ui.banner("warning", "With thousands of customers, almost every p-value is tiny.",
              "A small p-value says a link is unlikely to be chance, not that it is large or useful. Judge size by "
              "information value and AUC. Tests are not corrected for multiple comparisons.")
    out = pd.DataFrame({"Characteristic": f["label"], "Feature": f["feature"], "Test": f["test"],
                        "p-value": f["p_value"], "Univariate AUC": f["univariate_auc"],
                        "Information value": f["information_value"], "Strength": f["strength"],
                        "Spearman ρ": f["spearman_rho"]})
    st.dataframe(out, hide_index=True, width="stretch", height=420,
                 column_config={"p-value": st.column_config.NumberColumn(format="%.2e"),
                                "Univariate AUC": st.column_config.NumberColumn(format="%.3f"),
                                "Information value": st.column_config.NumberColumn(format="%.3f"),
                                "Spearman ρ": st.column_config.NumberColumn(format="%+.3f")})


def _outliers(ctx: Context) -> None:
    o = read_artefact(ctx, "analysis/outliers.parquet")
    if o is None or o.empty:
        ui.note("No outlier summary was saved.")
        return
    ui.section("Unusual values (IQR rule)", "Values below Q1 − 3×IQR or above Q3 + 3×IQR. They are kept, not "
                                            "removed: the models use binned or tree-based treatments that are "
                                            "robust to them.")
    o = o.sort_values("share", ascending=False)
    out = pd.DataFrame({"Characteristic": o["label"], "Median": o["median"], "Q1": o["q1"], "Q3": o["q3"],
                        "Below": o["below"], "Above": o["above"], "Share %": o["share"] * 100,
                        "Default rate among them %": o["outlier_default_rate"] * 100, "Min": o["min"], "Max": o["max"]})
    st.dataframe(out, hide_index=True, width="stretch", height=420,
                 column_config={"Share %": st.column_config.NumberColumn(format="%.2f%%"),
                                "Default rate among them %": st.column_config.NumberColumn(format="%.1f%%")})
