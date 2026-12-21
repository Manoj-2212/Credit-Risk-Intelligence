"""Risk Factors (Business) / Feature Associations (Analyst).

Which customer characteristics are associated with default? Everything here is computed
on the analysis sample (Train partition) only. Associations are not causes.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import entity, needs, show_bin, start_page

STRENGTH_ORDER = ["Very strong", "Strong", "Moderate", "Weak", "Very weak"]
STRENGTH_BADGE = {"Very strong": "error", "Strong": "warning", "Moderate": "info", "Weak": "neutral",
                  "Very weak": "neutral"}
STRENGTH_MEANING = {
    "Very strong": "separates defaulters from others very sharply",
    "Strong": "separates defaulters clearly",
    "Moderate": "helps separate defaulters",
    "Weak": "separates defaulters only slightly",
    "Very weak": "barely separates defaulters",
}


def render() -> None:
    ctx, _ = start_page("risk_factors")
    if needs(ctx, "risk factors", ["analysis"]):
        return
    factors = read_artefact(ctx, "analysis/factors.parquet")
    bins = read_artefact(ctx, "analysis/factor_bins.parquet")
    kpis = read_artefact(ctx, "eda/portfolio_kpis.parquet")
    if factors is None or bins is None or factors.empty:
        ui.unavailable("Risk factors", "The analysis produced no factors for this dataset.")
        return
    avg = float(kpis.iloc[0]["default_rate"]) if kpis is not None else float(
        bins.groupby("feature")["defaults"].sum().iloc[0] / bins.groupby("feature")["accounts"].sum().iloc[0])
    factors = factors.copy()
    factors["highest_shown"] = [show_bin(ctx, f, b) for f, b in zip(factors["feature"], factors["highest_bin"])]
    factors["lowest_shown"] = [show_bin(ctx, f, b) for f, b in zip(factors["feature"], factors["lowest_bin"])]

    ui.banner("info", "Associated with default does not mean causes default.",
              "A characteristic can be linked with default because it travels with something else (for example, "
              "lower credit limits are often given to customers who were already riskier). Use these results to "
              "decide where to look, and confirm with domain knowledge before changing policy.")
    _themes(ctx, factors)
    _ranking(ctx, factors)
    _detail(ctx, factors, bins, avg)


def _themes(ctx: Context, factors: pd.DataFrame) -> None:
    ui.section(ctx.t("Main themes", "Strongest feature per family"),
               ctx.t("The strongest characteristic in each area of customer information.",
                     "Highest information value within each feature family."))
    best = factors.sort_values("information_value", ascending=False).groupby("family", sort=False).head(1)
    items = []
    for f in best.itertuples():
        tone = "risk" if f.strength in ("Very strong", "Strong") else "info" if f.strength == "Moderate" else "neutral"
        items.append((tone, f"{f.family}: {f.label} ({str(f.strength).lower()}).",
                      f"{_direction_sentence(ctx, f)} Highest-risk group “{f.highest_shown}” defaults at "
                      f"{ui.fmt_pct(f.highest_rate)}; lowest “{f.lowest_shown}” at {ui.fmt_pct(f.lowest_rate)}."))
    ui.findings(items, title="By area of customer information")


def _direction_sentence(ctx: Context, f) -> str:
    ent = entity(ctx)
    d = str(f.direction)
    if d.startswith("Higher values, higher"):
        return f"{ent.capitalize()} with higher values default more often."
    if d.startswith("Higher values, lower"):
        return f"{ent.capitalize()} with higher values default less often."
    return "The default rate differs between groups without a simple up or down pattern."


def _ranking(ctx: Context, factors: pd.DataFrame) -> None:
    ui.section(ctx.t("All characteristics, strongest first", "Univariate association ranking"),
               ctx.t("Strength is measured by how differently defaulters and non-defaulters are spread across the "
                     "characteristic's groups. Click a column header to sort.",
                     "IV from Train-fitted bins (WoE with +0.5 smoothing); univariate AUC oriented ≥ 0.5; "
                     "Mann-Whitney U (numeric) or chi-square (category)."))
    c1, c2, c3 = st.columns([2, 2, 2])
    with c1:
        query = st.text_input("Search", placeholder="e.g. limit, late, repaid", key="fac_search")
    with c2:
        fams = st.multiselect("Area", sorted(factors["family"].unique()), key="fac_family", placeholder="All areas")
    with c3:
        strengths = st.multiselect("Strength", [s for s in STRENGTH_ORDER if s in set(factors["strength"])],
                                   key="fac_strength", placeholder="Any strength")
    view = factors
    if query:
        view = view[view["label"].str.lower().str.contains(query.lower(), regex=False)
                    | view["feature"].str.contains(query.lower(), regex=False)]
    if fams:
        view = view[view["family"].isin(fams)]
    if strengths:
        view = view[view["strength"].isin(strengths)]
    out = pd.DataFrame({"Rank": view["rank"], "Characteristic": view["label"], "Area": view["family"],
                        "Strength": view["strength"], "Direction": view["direction"],
                        "Highest-risk group": view["highest_shown"], "Its default rate %": view["highest_rate"] * 100,
                        "Lowest-risk group": view["lowest_shown"], "Its rate %": view["lowest_rate"] * 100})
    cfg = {"Its default rate %": st.column_config.NumberColumn(format="%.1f%%"),
           "Its rate %": st.column_config.NumberColumn("Lowest rate %", format="%.1f%%")}
    if ctx.analyst:
        out.insert(2, "Feature", view["feature"])
        out["IV"] = view["information_value"].round(3)
        out["AUC"] = view["univariate_auc"].round(3)
        out["Spearman ρ"] = view["spearman_rho"].round(3)
        out["Test"] = view["test"]
        out["p-value"] = view["p_value"].map(lambda p: f"{p:.1e}" if pd.notna(p) else "")
        out["Missing %"] = view["missing_share"] * 100
        cfg["Missing %"] = st.column_config.NumberColumn(format="%.1f%%")
    st.dataframe(out, hide_index=True, width="stretch", height=min(460, 38 + 35 * max(len(out), 1)),
                 column_config=cfg)
    ui.note(f"{len(out)} of {len(factors)} characteristics shown.")


def _detail(ctx: Context, factors: pd.DataFrame, bins: pd.DataFrame, avg: float) -> None:
    ent = entity(ctx)
    ui.section(ctx.t("Look at one characteristic", "Default rate by bin"),
               ctx.t(f"How the default rate changes across the groups of one characteristic, with the range the "
                     f"true rate very likely lies in.",
                     "Train-fitted bins (quantile, at most 10; categories with < 5% merged into Other)."))
    labels = factors["label"].tolist()
    label = st.selectbox("Characteristic", labels, key="fac_pick")
    f = factors[factors["label"] == label].iloc[0]
    data = bins[bins["feature"] == f["feature"]].sort_values("order").copy()
    data["level"] = [show_bin(ctx, f["feature"], b) for b in data["bin"]]
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.html(charts.risk_legend_html())
        theme.chart(charts.dot_whisker(data, avg), key=f"fac_chart_{f['feature']}")
    with right:
        info = ctx.ds.feature(f["feature"]) if any(x.name == f["feature"] for x in ctx.ds.features) else None
        kv = {"Area": f["family"], "Strength": f["strength"], "Direction": f["direction"]}
        if info is not None and info.description:
            kv = {"Meaning": info.description, **kv}
        if ctx.analyst:
            kv.update({"Information value": f"{f['information_value']:.3f}",
                       "Univariate AUC": f"{f['univariate_auc']:.3f}",
                       f"{f['test']} p-value": f"{f['p_value']:.1e}" if pd.notna(f["p_value"]) else "—",
                       "Missing": ui.fmt_pct(f["missing_share"])})
        else:
            kv["Ranks risk correctly"] = f"{f['univariate_auc']:.0%} of the time on its own"
        ui.key_values(kv)
        lines = [f"{label} {STRENGTH_MEANING.get(f['strength'], 'is linked with default')}.",
                 _direction_sentence(ctx, f),
                 f"“{f['highest_shown']}” defaults at {ui.fmt_pct(f['highest_rate'])}, "
                 f"{f['highest_rate'] / avg:.1f} times the {ui.fmt_pct(avg)} average." if avg else ""]
        if f["missing_share"] and f["missing_share"] > 0.01 and pd.notna(f["missing_rate"]):
            lines.append(f"{ui.fmt_pct(f['missing_share'])} of {ent} have no value here "
                         f"({show_bin(ctx, f['feature'], 'Not recorded').lower()}); they default at "
                         f"{ui.fmt_pct(f['missing_rate'])}.")
        if f["strength"] == "Very strong" and ctx.ds.kind == "uploaded":
            lines.append("Check this one: a very strong link can mean the column was recorded after the outcome "
                         "(for example, amounts recovered). If so, exclude it on the Datasets page.")
        ui.bullet_list([x for x in lines if x])
