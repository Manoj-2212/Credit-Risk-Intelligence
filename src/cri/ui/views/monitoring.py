"""Risk Monitoring (Business) / Drift and Stress Test (Analyst).

What is changing, what needs attention, and what if conditions get worse? Population
stability (PSI) uses bins fitted on the analysis sample; stress scenarios scale every
customer's predicted chance of default; factor shocks re-score customers with one
characteristic made worse. All of it comes from the frozen models.
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import MODEL_NAMES, entity, model_name, needs, start_page

PSI_BADGE = {"Stable": ("pass", "Stable"), "Moderate shift": ("warning", "Moderate shift"),
             "Significant shift": ("error", "Significant shift")}
SEVERITY_TONE = {"error": "risk", "warning": "watch", "info": "info"}
PART_NAMES = {"train_cv": "While building (cross-validation)", "calibration": "Reliability-tuning sample",
              "threshold": "Risk-limit check sample", "test": "Held-back test sample"}


def render() -> None:
    ctx, _ = start_page("monitoring")
    if needs(ctx, "risk monitoring", ["monitoring"]):
        return
    warnings = read_artefact(ctx, "monitoring/warnings.parquet")
    _warnings(ctx, warnings)
    tabs = st.tabs(["Stress scenarios", "Changes in customer data", "Model performance", "What-if by factor"])
    with tabs[0]:
        _stress(ctx)
    with tabs[1]:
        _changes(ctx)
    with tabs[2]:
        _performance(ctx)
    with tabs[3]:
        _shocks(ctx)


def _warnings(ctx: Context, w: pd.DataFrame | None) -> None:
    if w is None or w.empty:
        ui.findings([("good", "No early warnings.", "Every monitored measure is within its normal range.")],
                    title="Early warnings")
        return
    order = {"error": 0, "warning": 1, "info": 2}
    w = w.sort_values("severity", key=lambda s: s.map(order))
    ui.findings([(SEVERITY_TONE.get(r.severity, "info"), f"{r.area}: {r.title}.",
                  f"{r.detail}. Suggested next step: {r.action[0].lower() + r.action[1:]}.")
                 for r in w.itertuples()], title="Early warnings")


def _stress(ctx: Context) -> None:
    s = read_artefact(ctx, "monitoring/stress.parquet")
    ent = entity(ctx)
    ui.section(ctx.t("What if default risk rises?", "PD stress scenarios"),
               ctx.t(f"Each scenario multiplies every {ctx.ds.entity_label}'s predicted chance of default (for "
                     "example, ×1.5 for a downturn). These are simple sensitivity tests, not economic forecasts.",
                     "PD × multiplier, capped at 1; bands and limit from the frozen run."))
    if s is None or s.empty:
        ui.note("No stress results were saved.")
        return
    base = s.iloc[0]
    t = s.copy()
    t["rate_txt"] = t["expected_default_rate"].map(ui.fmt_pct)
    t["def_txt"] = t["expected_defaults"].map(lambda v: f"{v:,.0f}")
    t["over_txt"] = [f"{n:,} ({ui.fmt_pct(sh)})" for n, sh in zip(t["accounts_over_limit"], t["share_over_limit"])]
    cols = [ui.Col("scenario", "Scenario", "strong_nowrap"), ui.Col("rate_txt", "Expected default rate", "nowrap"),
            ui.Col("def_txt", "Expected defaults", "nowrap"), ui.Col("over_txt", "Above the risk limit", "nowrap")]
    if t["amount_at_risk"].notna().any():
        t["amt_txt"] = t["amount_at_risk"].map(lambda v: ui.fmt_money(v, ctx.ds.currency or ""))
        t["amt_chg"] = [("—" if i == 0 else f"+{(v / base['amount_at_risk'] - 1):.0%}")
                        for i, v in enumerate(t["amount_at_risk"])]
        cols += [ui.Col("amt_txt", "Amount at risk", "nowrap"), ui.Col("amt_chg", "vs baseline", "muted_nowrap")]
    ui.table(t, cols)
    left, right = st.columns([2, 3], gap="large")
    with left:
        worst = s.iloc[-1]
        ui.bullet_list([
            f"If default risk doubled, about {worst['expected_defaults']:,.0f} {ent} would be expected to default "
            f"instead of {base['expected_defaults']:,.0f}.",
            f"{ui.fmt_pct(worst['share_over_limit'])} of {ent} would be above the current risk limit, against "
            f"{ui.fmt_pct(base['share_over_limit'])} today.",
            "Doubling is a severe test; real downturns affect customers unevenly, which this simple scaling does "
            "not capture."])
    with right:
        long = s.melt(id_vars="scenario", value_vars=[f"band_{b}" for b in charts.BAND_ORDER],
                      var_name="band", value_name="accounts")
        long["band"] = long["band"].str.replace("band_", "")
        long["share"] = long["accounts"] / long.groupby("scenario")["accounts"].transform("sum")
        chart = alt.Chart(long).mark_bar(height={"band": 0.6}, stroke="#ffffff", strokeWidth=1).encode(
            y=alt.Y("scenario:N", sort=s["scenario"].tolist(), title=None),
            x=alt.X("share:Q", stack="normalize", title="Share of customers", axis=alt.Axis(format=".0%")),
            color=alt.Color("band:N", sort=charts.BAND_ORDER, title="Risk band",
                            scale=alt.Scale(domain=charts.BAND_ORDER, range=charts.BAND_COLORS),
                            legend=alt.Legend(orient="top")),
            order=alt.Order("band_order:Q"),
            tooltip=[alt.Tooltip("scenario:N", title="Scenario"), alt.Tooltip("band:N", title="Band"),
                     alt.Tooltip("accounts:Q", title="Customers", format=","),
                     alt.Tooltip("share:Q", title="Share", format=".1%")]
        ).transform_calculate(band_order=f"indexof({charts.BAND_ORDER!r}, datum.band)").properties(height=220)
        st.html('<div class="cri-sub">How the risk mix shifts</div>')
        theme.chart(chart, key="mon_stress_mix")


def _changes(ctx: Context) -> None:
    psi = read_artefact(ctx, "monitoring/psi_partitions.parquet")
    monthly = read_artefact(ctx, "monitoring/monthly_behaviour.parquet")
    periods = read_artefact(ctx, "monitoring/period_changes.parquet")
    ui.section(ctx.t("Have customers changed?", "Population stability index (PSI)"),
               ctx.t("Compares how customers are spread across each characteristic in different groups. Under 0.10 "
                     "is stable, 0.10 to 0.25 a moderate shift worth watching, above 0.25 a significant shift that "
                     "can make model predictions less reliable.",
                     "PSI with Train-fitted bins; < 0.10 stable, 0.10–0.25 moderate, ≥ 0.25 significant."))
    if periods is not None and not periods.empty and "psi" in periods:
        _period_view(ctx, periods)
    elif monthly is not None and not monthly.empty:
        _monthly_view(ctx, monthly)
    if psi is not None and not psi.empty:
        st.html('<div class="cri-sub">Groups set aside for model checks, compared with the analysis sample</div>')
        ui.note("These groups were drawn at random from the same data, so they are expected to be stable. A shift "
                "here would point to a problem with the split, not a change in customers.")
        wide = psi.pivot_table(index="label", columns="compared", values="psi").reset_index()
        wide["worst"] = wide[[c for c in ("calibration", "threshold", "test") if c in wide]].max(axis=1)
        wide = wide.sort_values("worst", ascending=False)
        n_shift = int((wide["worst"] >= 0.10).sum())
        ui.findings([("good" if n_shift == 0 else "watch",
                      f"{len(wide) - n_shift} of {len(wide)} characteristics are stable across every group.",
                      "" if n_shift == 0 else f"{n_shift} show at least a moderate shift.")], title="Stability")
        out = wide.rename(columns={"label": "Characteristic", "calibration": "Reliability sample",
                                   "threshold": "Limit-check sample", "test": "Test sample", "worst": "Largest PSI"})
        st.dataframe(out, hide_index=True, width="stretch", height=300,
                     column_config={c: st.column_config.NumberColumn(format="%.4f") for c in out.columns[1:]})


def _monthly_view(ctx: Context, monthly: pd.DataFrame) -> None:
    st.html('<div class="cri-sub">Month by month (April to September 2005)</div>')
    m = monthly.copy()
    m["month"] = m["period_month"].dt.strftime("%b %Y")
    left, right = st.columns([3, 2], gap="large")
    with left:
        chart = alt.Chart(m).mark_line(point=alt.OverlayMarkDef(filled=True, size=50), strokeWidth=2,
                                       color=theme.SERIES[0]).encode(
            x=alt.X("month:O", sort=m["month"].tolist(), title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("bill_psi_vs_first:Q", title="Change in bill amounts vs April (PSI)", axis=alt.Axis(grid=True)),
            tooltip=[alt.Tooltip("month:O", title="Month"),
                     alt.Tooltip("bill_psi_vs_first:Q", title="PSI vs April", format=".3f"),
                     alt.Tooltip("share_late_2plus:Q", title="2+ months late", format=".1%"),
                     alt.Tooltip("mean_paid_ratio:Q", title="Average repaid vs billed", format=".1%")])
        rules = alt.Chart(pd.DataFrame({"y": [0.10, 0.25], "t": ["Watch", "Significant"]})).mark_rule(
            strokeDash=[4, 3], color=theme.INK_FAINT).encode(y="y:Q")
        theme.chart(alt.layer(rules, chart).properties(height=230), key="mon_monthly")
    with right:
        last = m.iloc[-1]
        ui.bullet_list([
            f"By {last['month']}, the spread of bill amounts has a PSI of {last['bill_psi_vs_first']:.3f} against "
            f"April: {_psi_word(last['bill_psi_vs_first'])}.",
            f"{ui.fmt_pct(last['share_late_2plus'])} of customers were two or more months late in {last['month']}, "
            f"against {ui.fmt_pct(m.iloc[0]['share_late_2plus'])} in {m.iloc[0]['month']}.",
            "Bills tend to grow over time as balances build, so a slow rise is normal; a jump would deserve a look."])


def _period_view(ctx: Context, periods: pd.DataFrame) -> None:
    st.html('<div class="cri-sub">Each period compared with the first period</div>')
    score = periods[periods["feature"] == "__score__"]
    if not score.empty:
        theme.chart(charts.line_rate(score.assign(period=score["period"].astype(str)), "period", "psi",
                                     y_title="Shift in predicted risk (PSI)", fmt=".2f"), key="mon_period")
    worst = periods[periods["feature"] != "__score__"].sort_values("psi", ascending=False).head(15)
    worst = worst.assign(status=worst["psi"].map(lambda v: PSI_BADGE[_psi_word(v, True)]))
    ui.table(worst, [ui.Col("label", "Characteristic", "strong"), ui.Col("period", "Period", "nowrap"),
                     ui.Col("accounts", entity(ctx).capitalize(), "int"),
                     ui.Col("status", "Reading", "badge")],
             caption="The 15 largest shifts across all periods.")


def _psi_word(v: float, key: bool = False) -> str:
    if v < 0.10:
        return "Stable" if key else "stable"
    if v < 0.25:
        return "Moderate shift" if key else "a moderate shift worth watching"
    return "Significant shift" if key else "a significant shift"


def _performance(ctx: Context) -> None:
    perf = read_artefact(ctx, "monitoring/performance.parquet")
    ui.section(ctx.t("Is the model performing consistently?", "Performance by partition"),
               ctx.t("Ranking accuracy and prediction error on each group of customers. Consistent figures mean the "
                     "model behaves the same on data it was not built on.",
                     "ROC-AUC and Brier by partition; Train = 5-fold CV mean."))
    if perf is None or perf.empty:
        ui.note("No performance results were saved.")
        return
    p = perf[perf["metric"].isin(["roc_auc", "brier"])].copy()
    p["where"] = p["partition"].map(PART_NAMES).fillna(p["partition"])
    p["model_name"] = p["model"].map(lambda k: MODEL_NAMES.get(k, (k, k))[1 if ctx.analyst else 0])
    auc = p[p["metric"] == "roc_auc"]
    chart = alt.Chart(auc).mark_point(filled=True, size=90).encode(
        y=alt.Y("where:N", sort=list(PART_NAMES.values()), title=None, axis=alt.Axis(labelLimit=260)),
        x=alt.X("value:Q", title="Ranking accuracy (ROC-AUC)", scale=alt.Scale(zero=False),
                axis=alt.Axis(format=".2f", grid=True)),
        color=alt.Color("model_name:N", title=None, scale=alt.Scale(range=theme.SERIES[:3]),
                        legend=alt.Legend(orient="top")),
        shape=alt.Shape("model_name:N", legend=None),
        tooltip=[alt.Tooltip("model_name:N", title="Model"), alt.Tooltip("where:N", title="Sample"),
                 alt.Tooltip("value:Q", title="ROC-AUC", format=".3f")]).properties(height=200)
    theme.chart(chart, key="mon_perf")
    wide = p.pivot_table(index=["model_name", "where"], columns="metric", values="value").reset_index()
    wide = wide.rename(columns={"model_name": "Model", "where": "Sample", "roc_auc": "Ranking accuracy (AUC)",
                                "brier": "Prediction error (Brier)"})
    st.dataframe(wide, hide_index=True, width="stretch",
                 column_config={"Ranking accuracy (AUC)": st.column_config.NumberColumn(format="%.3f"),
                                "Prediction error (Brier)": st.column_config.NumberColumn(format="%.4f")})


def _shocks(ctx: Context) -> None:
    sh = read_artefact(ctx, "monitoring/factor_shocks.parquet")
    ent = entity(ctx)
    ui.section(ctx.t("What if one characteristic gets worse for everyone?", "Single-factor sensitivity"),
               ctx.t(f"Re-scores every {ctx.ds.entity_label} with one characteristic made worse and everything else "
                     "unchanged. It shows how sensitive the model is to that factor; real changes rarely move "
                     "one factor alone.",
                     "Counts move one unit in the risky direction (clipped to the observed range); amounts ±20%. "
                     "Primary model."))
    if sh is None or sh.empty:
        ui.note("No numeric factor with a clear direction was available for this test.")
        return
    t = sh.copy()
    t["before"] = t["baseline_mean_pd"].map(ui.fmt_pct)
    t["after"] = t["shocked_mean_pd"].map(ui.fmt_pct)
    t["more"] = (t["shocked_over_limit"] - t["baseline_over_limit"]).map(lambda v: f"{v:+,}")
    ui.table(t, [ui.Col("label", "Characteristic", "strong"), ui.Col("change", "Change applied", "muted"),
                 ui.Col("before", "Average predicted chance, now", "nowrap"),
                 ui.Col("after", "After the change", "nowrap"),
                 ui.Col("more", f"{ent.capitalize()} newly above the limit", "nowrap")])
    big = t.loc[(t["shocked_mean_pd"] - t["baseline_mean_pd"]).idxmax()]
    ui.note(f"The model is most sensitive to {big['label'].lower()} among those tested: the change moves the "
            f"average predicted chance from {big['before']} to {big['after']}.")
