"""Loan Portfolio (Business) / Portfolio Overview (Analyst).

How is the portfolio performing, how much of it is at risk, and what needs attention?
Observed default figures come from the analysis sample (Train partition); risk bands
come from the frozen model's scores of every account (no labels needed).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import entity, model_name, needs, show_bin, start_page

BAND_BADGE = {"Low": ("pass", "Low"), "Moderate": ("info", "Moderate"), "High": ("warning", "High"),
              "Very high": ("error", "Very high")}
BAND_RANGE = {"Low": "under 10%", "Moderate": "10% to 20%", "High": "20% to 40%", "Very high": "40% or more"}


def money(ctx: Context, v) -> str:
    return ui.fmt_money(v, ctx.ds.currency or "")


def render() -> None:
    ctx, _ = start_page("portfolio")
    if needs(ctx, "portfolio figures", ["ingest"]):
        return
    kpis = read_artefact(ctx, "eda/portfolio_kpis.parquet")
    segs = read_artefact(ctx, "eda/segment_rates.parquet")
    factors = read_artefact(ctx, "analysis/factors.parquet")
    scores = read_artefact(ctx, "explain/scores.parquet")
    bands = read_artefact(ctx, "evaluation/risk_bands.parquet")
    metrics = read_artefact(ctx, "evaluation/test_metrics.parquet")
    warnings = read_artefact(ctx, "monitoring/warnings.parquet")
    k = kpis.iloc[0] if kpis is not None and not kpis.empty else None

    _headline(ctx, k, scores)
    _key_findings(ctx, k, segs, factors, scores, metrics, warnings)

    ui.section(ctx.t("How is the portfolio spread across risk levels?", "Risk-band distribution"),
               ctx.t("Every customer's predicted chance of default, grouped into four risk bands. The table "
                     "checks each band against what actually happened to customers the models had not seen.",
                     "Primary model, calibrated PD, all accounts. Observed rate on Test (frozen run) with Wilson "
                     "intervals."))
    if scores is None:
        needs(ctx, "risk bands", ["explain"])
    else:
        _risk_bands(ctx, scores, bands)
    ui.section(ctx.t("Which customer groups need attention?", "Highest-rate segments"),
               ctx.t("Groups whose default rate is clearly above average (their whole 95% range is above it). "
                     "Groups under 2% of customers are left out.",
                     "Levels with CI entirely above the Train average and share ≥ 2%, sorted by rate."))
    if segs is None or k is None:
        needs(ctx, "customer groups", ["eda"])
    else:
        _attention(ctx, segs, float(k["default_rate"]))

    _trend(ctx)
    if factors is not None:
        ui.section(ctx.t("What is associated with default?", "Strongest associations (information value)"),
                   ctx.t("The five customer characteristics most strongly linked with default in the analysis "
                         "sample. Association is not cause: these show where to look, not why customers default.",
                         "Top five features by IV, Train only."))
        _top_factors(ctx, factors)


# --------------------------------------------------------------------------------
def _headline(ctx: Context, k, scores: pd.DataFrame | None) -> None:
    ent = entity(ctx)
    items: list[ui.Kpi] = []
    ingest = ctx.stage("ingest") or {}
    total = int(k["all_accounts"]) if k is not None and "all_accounts" in k and not pd.isna(k["all_accounts"]) \
        else ingest.get("loaded_rows")
    items.append(ui.Kpi(
        f"{ent.capitalize()} in portfolio", ui.fmt_int(total), ctx.ds.name[:42],
        explain=ui.Explain(
            f"The number of {ent} in the loaded data.",
            "Every other figure is a share of this portfolio.",
            f"{ui.fmt_int(total)} {ent} are analysed.",
            "Check Data Health if this differs from the number you expected.")))
    if k is not None and "exposure_total" in k and not pd.isna(k["exposure_total"]):
        word = "Total credit limits" if ctx.ds.spec is not None else "Total loan amount"
        items.append(ui.Kpi(word, money(ctx, k["exposure_total"]), f"Median {money(ctx, k['exposure_median'])}",
                            explain=ui.Explain(
                                f"The sum of {'credit limits' if ctx.ds.spec is not None else 'loan amounts'} "
                                f"across all {ent}.",
                                "It is the most the bank could lose if every customer defaulted on the full amount.",
                                f"The typical {ctx.ds.entity_label} is {money(ctx, k['exposure_median'])}.",
                                "Compare it with the amount at risk to see how concentrated the risk is.")))
    if k is not None:
        rate = float(k["default_rate"])
        one_in = round(1 / rate) if rate > 0 else None
        items.append(ui.Kpi(
            ctx.t(f"{ent.capitalize()} in default", "Default rate (Train)"), ui.fmt_pct(rate),
            f"95% range {ui.fmt_ci(k['ci_low'], k['ci_high'])}",
            swatch=theme.RISK["higher"]["color"] if rate >= 0.2 else None,
            explain=ui.Explain(
                f"The share of {ent} in the analysis sample that went into default ({ctx.ds.outcome_label}).",
                "It is the portfolio's basic loss frequency: it drives provisions, pricing and how strict "
                "lending rules need to be.",
                (f"About 1 in {one_in} {ent} defaulted. The true rate for this population is very likely between "
                 f"{ui.fmt_ci(k['ci_low'], k['ci_high'])}.") if one_in else "No defaults were observed.",
                f"See Customer Groups for where it is concentrated. The analysis sample is "
                f"{ui.fmt_int(k['accounts'])} {ent}; the rest is held back to test the models fairly.")))
    if scores is not None:
        high = scores["risk_band"].isin(["High", "Very high"])
        share = float(high.mean())
        sub = f"{ui.fmt_int(high.sum())} {ent}"
        exp_share = None
        if "exposure" in scores:
            e = pd.to_numeric(scores["exposure"], errors="coerce")
            exp_share = float(e[high].sum() / e.sum()) if e.sum() else None
            if exp_share is not None:
                sub += f" · {ui.fmt_pct(exp_share)} of credit"
        items.append(ui.Kpi(ctx.t("At high risk", "High + Very high band"), ui.fmt_pct(share), sub,
                            swatch=theme.RISK["higher"]["color"] if share > 0.25 else None,
                            explain=ui.Explain(
                                "Customers whose predicted chance of default is 20% or more.",
                                "They are where most future defaults will come from and where reviews pay off.",
                                f"{ui.fmt_pct(share)} of {ent} are in these bands"
                                + (f", holding {ui.fmt_pct(exp_share)} of total credit." if exp_share else "."),
                                "Open Lending Risk Limit to see how many would be reviewed at different limits.")))
        exp_def = float(scores["pd"].sum())
        if "amount_at_risk" in scores:
            items.append(ui.Kpi(ctx.t("Amount at risk", "Σ PD × exposure"),
                                money(ctx, scores["amount_at_risk"].sum()),
                                f"Expected defaults {ui.fmt_int(exp_def)}",
                                explain=ui.Explain(
                                    "Each customer's predicted chance of default multiplied by their credit, summed.",
                                    "It turns risk into money: a guide to how much credit sits with customers "
                                    "likely to default.",
                                    f"About {money(ctx, scores['amount_at_risk'].sum())}. It assumes the full amount "
                                    "is lost, so it is an upper bound on loss, not a loss forecast.",
                                    "Stress scenarios on Risk Monitoring show how this grows if conditions worsen.")))
        else:
            items.append(ui.Kpi("Expected defaults", ui.fmt_int(exp_def), "From model predictions",
                                explain=ui.Explain(
                                    "The sum of every customer's predicted chance of default.",
                                    "It estimates how many customers will default.",
                                    f"About {ui.fmt_int(exp_def)} {ent} are expected to default.",
                                    "Compare with the observed default rate to check the model's reliability.")))
    ui.kpi_strip(items)
    ui.kpi_explanations(items)


def _key_findings(ctx: Context, k, segs, factors, scores, metrics, warnings) -> None:
    items = []
    ent = entity(ctx)
    if k is not None:
        rate = float(k["default_rate"])
        if rate > 0:
            items.append(("risk" if rate >= 0.15 else "info", f"{ui.fmt_pct(rate)} of {ent} defaulted.",
                          f"That is about 1 in {round(1 / rate)}: in 1,000 similar {ent}, expect roughly "
                          f"{round(rate * 1000):,} defaults."))
    if segs is not None and k is not None and not segs.empty:
        avg = float(k["default_rate"])
        cand = segs[(~segs["small_sample"]) & (segs["share_of_accounts"] >= 0.02) & (segs["ci_low"] > avg)]
        if not cand.empty:
            top = cand.sort_values("default_rate", ascending=False).iloc[0]
            items.append(("risk", f"{top['segment_title']} “{show_bin(ctx, top['segment'], top['level'])}” defaults at "
                                  f"{ui.fmt_pct(top['default_rate'])}.",
                          f"{top['default_rate'] / avg:.1f} times the average; {ui.fmt_pct(top['share_of_accounts'])} "
                          f"of {ent} are in this group."))
        low = segs[(~segs["small_sample"]) & (segs["share_of_accounts"] >= 0.05) & (segs["ci_high"] < avg)]
        if not low.empty:
            best = low.sort_values("default_rate").iloc[0]
            items.append(("good", f"Lowest risk: {best['segment_title'].lower()} “{best['level']}” at "
                                  f"{ui.fmt_pct(best['default_rate'])}.",
                          f"{ui.fmt_pct(best['share_of_accounts'])} of {ent} are in this group."))
    if factors is not None and not factors.empty:
        f = factors.iloc[0]
        items.append(("info", f"{f['label']} is the characteristic most strongly linked with default.",
                      f"Strength: {str(f['strength']).lower()}. Its highest-risk group "
                      f"(“{show_bin(ctx, f['feature'], f['highest_bin'])}”) "
                      f"defaults at {ui.fmt_pct(f['highest_rate'])}. Linked does not mean it causes default."))
    if metrics is not None and scores is not None:
        primary = (ctx.stage("models") or {}).get("primary_model")
        auc = metrics[(metrics["model"] == primary) & (metrics["metric"] == "roc_auc")]
        if not auc.empty:
            v = float(auc["value"].iloc[0])
            items.append(("info", f"The {model_name(ctx, primary).split(' (')[0].lower()} ranks risk correctly "
                                  f"{v:.0%} of the time on {ent} it had not seen.",
                          "Take one customer who defaulted and one who did not: this is how often the model gave "
                          "the defaulter the higher risk (50% would be guessing)."))
    if warnings is not None:
        n = int(warnings["severity"].isin(["error", "warning"]).sum())
        if n:
            items.append(("watch", f"{n} early warning{'s' if n > 1 else ''} on Risk Monitoring.",
                          str(warnings.iloc[0]["title"]) + "."))
    ui.findings(items)


def _risk_bands(ctx: Context, scores: pd.DataFrame, bands: pd.DataFrame | None) -> None:
    g = scores.groupby("risk_band").agg(accounts=("pd", "size"), mean_pd=("pd", "mean"))
    if "exposure" in scores:
        g["exposure"] = pd.to_numeric(scores["exposure"], errors="coerce").groupby(scores["risk_band"]).sum()
    g = g.reindex([b for b in charts.BAND_ORDER if b in g.index]).reset_index().rename(columns={"risk_band": "band"})
    g["share"] = g["accounts"] / g["accounts"].sum()
    left, right = st.columns([2, 3], gap="large")
    with left:
        theme.chart(charts.band_bars(g, "accounts", entity(ctx).capitalize()), key="pf_bands")
    primary = (ctx.stage("models") or {}).get("primary_model")
    if bands is not None and primary:
        b = bands[bands["model"] == primary][["band", "observed", "ci_low", "ci_high"]]
        g = g.merge(b, on="band", how="left")
    g["range"] = g["band"].map(BAND_RANGE)
    g["band_badge"] = g["band"].map(BAND_BADGE)
    cols = [ui.Col("band_badge", "Risk band", "badge"), ui.Col("range", "Predicted chance", "muted_nowrap"),
            ui.Col("accounts", entity(ctx).capitalize(), "int"), ui.Col("share", "Share", "pct")]
    if "exposure" in g:
        g["exposure_share"] = g["exposure"] / g["exposure"].sum()
        cols.append(ui.Col("exposure_share", "Share of credit", "pct"))
    if "observed" in g:
        g["check"] = [f"{ui.fmt_pct(o)} ({ui.fmt_ci(lo, hi)})" for o, lo, hi in zip(g["observed"], g["ci_low"],
                                                                                   g["ci_high"])]
        cols.append(ui.Col("check", ctx.t("Actually defaulted", "Observed (Test)"), "nowrap"))
    with right:
        ui.table(g, cols, caption=ctx.t("“Actually defaulted” uses held-back customers the models never saw, so it is "
                                    "a fair check that each band means what it says.",
                                        "Observed = Test partition, frozen run; bands from calibrated PD."))


def _attention(ctx: Context, segs: pd.DataFrame, avg: float) -> None:
    cand = segs[(~segs["small_sample"]) & (segs["share_of_accounts"] >= 0.02) & (segs["ci_low"] > avg)].copy()
    if cand.empty:
        ui.note("No group's default rate is clearly above the average.")
        return
    cand = cand.sort_values("default_rate", ascending=False).head(6)
    cand["group"] = cand["segment_title"] + ": " + [show_bin(ctx, s_, lv) for s_, lv in zip(cand["segment"],
                                                                                          cand["level"])]
    cand["times"] = (cand["default_rate"] / avg).map(lambda v: f"{v:.1f}×")
    left, right = st.columns([1, 1], gap="large")
    with left:
        theme.chart(charts.rate_bars(cand, "group", avg), key="pf_attention")
    with right:
        ui.table(cand, [ui.Col("group", "Group", "strong"), ui.Col("accounts", ctx.t("Customers", "Accounts"), "int"),
                    ui.Col("share_of_accounts", "Share", "pct"), ui.Col("default_rate", "Default rate", "pct"),
                        ui.Col("times", "vs average", "muted")],
                 caption=f"Dashed line on the chart: the {ui.fmt_pct(avg)} average. Lines across each bar: 95% range.")


def _trend(ctx: Context) -> None:
    trend = read_artefact(ctx, "analysis/trend.parquet")
    monthly = read_artefact(ctx, "monitoring/monthly_behaviour.parquet")
    if trend is not None and not trend.empty:
        ui.section(ctx.t("How has the default rate changed over time?", "Default rate by period (Train)"),
                   "Default rate of customers grouped by their date, with its 95% range. Periods with few customers "
                   "have wide ranges.")
        left, right = st.columns([3, 2], gap="large")
        with left:
            theme.chart(charts.line_rate(trend, "period_start", "default_rate", y_title="Default rate",
                                         band=("ci_low", "ci_high")), key="pf_trend")
        with right:
            ui.table(trend.tail(8).iloc[::-1], [ui.Col("period", "Period", "strong"),
                                                ui.Col("accounts_all", "Customers", "int"),
                                                ui.Col("default_rate", "Default rate", "pct")])
    elif monthly is not None and not monthly.empty:
        ui.section(ctx.t("How has repayment behaviour changed month by month?", "Monthly behaviour, all accounts"),
                   "Share of customers two or more months late in each month of the observation window "
                   "(April to September 2005). Default is measured in the month after.")
        left, right = st.columns([3, 2], gap="large")
        data = monthly.copy()
        data["month"] = data["period_month"].dt.strftime("%b %Y")
        with left:
            theme.chart(charts.line_rate(data, "month", "share_late_2plus",
                                         y_title="Customers 2+ months late", fmt=".1%",
                                         color=theme.RISK["higher"]["color"]), key="pf_monthly")
        with right:
            data["paid_share"] = data["paid"] / data["billed"]
            ui.table(data.iloc[::-1], [ui.Col("month", "Month", "strong"),
                                       ui.Col("share_late_2plus", "2+ months late", "pct"),
                                       ui.Col("billed", "Total billed", "money"),
                                       ui.Col("paid_share", "Repaid vs billed", "pct")],
                     caption="Being one month late is recorded almost only in September, so the chart uses delays "
                             "of two or more months, which are comparable across months.")
    elif ctx.ds.kind == "uploaded" and "date" not in ctx.ds.business:
        ui.section("How has the default rate changed over time?")
        ui.unavailable("A trend over time", "No date column was mapped for this dataset, so customers cannot be "
                       "placed in time.", how="Map a date column on the Datasets page to add this view.")


def _top_factors(ctx: Context, factors: pd.DataFrame) -> None:
    top = factors.head(5).copy()
    tone = {"Very strong": ("error", "Very strong"), "Strong": ("warning", "Strong"),
            "Moderate": ("info", "Moderate"), "Weak": ("neutral", "Weak"), "Very weak": ("neutral", "Very weak")}
    top["str"] = top["strength"].map(lambda s: tone.get(s, ("neutral", s)))
    top["story"] = [f"Highest risk: “{show_bin(ctx, f, h)}” at {ui.fmt_pct(hr)}; lowest: “{show_bin(ctx, f, lo)}” "
                    f"at {ui.fmt_pct(lr)}"
                    for f, h, hr, lo, lr in zip(top["feature"], top["highest_bin"], top["highest_rate"],
                                                top["lowest_bin"], top["lowest_rate"])]
    cols = [ui.Col("rank", "#", "muted"), ui.Col("label", "Characteristic", "strong"),
            ui.Col("str", "Link with default", "badge"), ui.Col("story", "What the data shows", "wrap")]
    if ctx.analyst:
        top["iv"] = top["information_value"].map(lambda v: f"{v:.3f}")
        cols.insert(3, ui.Col("iv", "IV", "muted"))
    ui.table(top, cols)
