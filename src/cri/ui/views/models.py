"""Compare Risk Models (Business) / Model Comparison (Analyst).

How well does each model separate customers who default from those who do not, and can
its predicted probabilities be taken at face value? All figures here come from the Test
partition, read once for the frozen run, with 2,000-sample bootstrap 95% ranges.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact, read_json
from cri.ui.views.common import MODEL_NAMES, entity, model_name, needs, start_page

ORDER = ["lightgbm", "logistic", "scorecard"]


def render() -> None:
    ctx, _ = start_page("risk_models")
    if needs(ctx, "model comparison", ["models"]):
        return
    frozen = read_json(ctx, "models/frozen.json") or {}
    primary = frozen.get("primary_model")
    cv = read_artefact(ctx, "models/cv_summary.parquet")
    metrics = read_artefact(ctx, "evaluation/test_metrics.parquet")
    if metrics is None:
        ui.banner("info", "The models are trained but not yet tested on held-back customers.",
                  "Only cross-validation results from the analysis sample are shown. Run the final test to compare "
                  "the models fairly.")
        if cv is not None:
            _cv_table(ctx, cv, primary)
        needs(ctx, "the final test", ["evaluation"])
        return
    m = metrics.pivot_table(index="model", columns="metric", values="value")
    lo = metrics.pivot_table(index="model", columns="metric", values="ci_low")
    hi = metrics.pivot_table(index="model", columns="metric", values="ci_high")
    models = [x for x in ORDER if x in m.index]
    paired = read_artefact(ctx, "evaluation/paired_differences.parquet")

    _findings(ctx, m, lo, hi, paired, primary, models)
    _comparison(ctx, m, lo, hi, models, primary, frozen)

    left, right = st.columns(2, gap="large")
    names = {k: model_name(ctx, k).split(" (")[0] if not ctx.analyst else MODEL_NAMES[k][1] for k in models}
    curves = read_artefact(ctx, "evaluation/curves.parquet")
    rel = read_artefact(ctx, "evaluation/reliability.parquet")
    with left:
        ui.section(ctx.t("How well does each model separate risk?", "ROC curve (Test)"),
                   ctx.t("Each line shows the share of defaulters caught (up) against the share of good customers "
                         "wrongly flagged (across) as the risk limit moves. Higher and further left is better; "
                         "the dashed diagonal is guessing.", "Test partition; dashed line = random ranking."))
        if curves is not None:
            theme.chart(charts.roc_chart(curves, names), key="mdl_roc")
    with right:
        ui.section(ctx.t("Can the predicted chances be trusted?", "Reliability diagram (Test)"),
                   ctx.t("Customers grouped by predicted chance of default. If predictions are reliable, each "
                         "point sits on the dashed line: customers predicted at 30% really default about 30% of the "
                         "time. Vertical lines show each group's 95% range.",
                         "Ten equal-count bins of calibrated PD; Wilson intervals for the observed rate."))
        if rel is not None:
            pick = st.segmented_control("Model", models, format_func=lambda k: names[k],
                                        default=primary if primary in models else models[0], key="mdl_rel")
            theme.chart(charts.reliability_chart(rel[rel["model"] == (pick or models[0])], names),
                        key=f"mdl_rel_{pick}")
    _paired(ctx, paired, names)
    if cv is not None:
        _cv_vs_test(ctx, cv, m, models, names)


def _findings(ctx, m, lo, hi, paired, primary, models) -> None:
    items = []
    best = m["roc_auc"].idxmax()
    items.append(("info", f"{model_name(ctx, best).split(' (')[0]} separates risk best: right "
                          f"{m.loc[best, 'roc_auc']:.0%} of the time (95% range {lo.loc[best, 'roc_auc']:.0%} to "
                          f"{hi.loc[best, 'roc_auc']:.0%}).",
                  "Picking one customer who defaulted and one who did not, this is how often the model gives the "
                  "defaulter the higher risk. 50% would be guessing and 100% perfect ranking."))
    if paired is not None:
        for other in [x for x in models if x != best]:
            r = paired[(paired["metric"] == "roc_auc") & (((paired["model_a"] == best) & (paired["model_b"] == other))
                                                          | ((paired["model_a"] == other) & (paired["model_b"] == best)))]
            if r.empty:
                continue
            r = r.iloc[0]
            clear = r["ci_low"] > 0 or r["ci_high"] < 0
            items.append(("good" if clear else "neutral",
                          f"Versus the {model_name(ctx, other).split(' (')[0].lower()}: "
                          f"{'a real difference' if clear else 'no clear difference'} "
                          f"({abs(r['difference']) * 100:.1f} points).",
                          "The 95% range of the difference excludes zero." if clear else
                          "The 95% range of the difference includes zero, so the simpler model may serve as well."))
    if primary in m.index:
        mp, ob = m.loc[primary, "mean_pd"], m.loc[primary, "observed_rate"]
        slope = m.loc[primary, "calibration_slope"]
        tone = "good" if abs(mp - ob) < 0.02 and 0.8 <= slope <= 1.2 else "watch"
        items.append((tone, f"Predicted chances are {'reliable' if tone == 'good' else 'somewhat off'} on average: "
                            f"{ui.fmt_pct(mp)} predicted against {ui.fmt_pct(ob)} observed.",
                      "A calibration slope near 1 (here " + f"{slope:.2f}" + ") means high and low predictions are "
                      "neither too extreme nor too cautious."))
    ui.findings(items, title="What the test shows")


def _comparison(ctx, m, lo, hi, models, primary, frozen) -> None:
    limit = frozen.get("risk_limit")
    ui.section(ctx.t("Side by side", "Test metrics with bootstrap 95% intervals"),
               ctx.t(f"Measured on {entity(ctx)} the models never saw. Cost assumes a missed default costs "
                     f"{_ratio(frozen)} times the margin earned on a good customer.",
                     f"Test partition, frozen run {str(frozen.get('run_id', ''))[:8]}; risk limit t* = "
                     f"{limit}; row bootstrap, 2,000 resamples."))
    rows = []
    for k in models:
        rows.append({
            "model": model_name(ctx, k) + (" · primary" if k == primary else ""),
            "auc": f"{m.loc[k, 'roc_auc']:.3f} ({lo.loc[k, 'roc_auc']:.3f}–{hi.loc[k, 'roc_auc']:.3f})",
            "brier": f"{m.loc[k, 'brier']:.4f}",
            "reliab": f"{ui.fmt_pct(m.loc[k, 'mean_pd'])} vs {ui.fmt_pct(m.loc[k, 'observed_rate'])}",
            "caught": m.loc[k, "defaults_caught_share"], "flagged": m.loc[k, "flagged_share"],
            "cost": f"{m.loc[k, 'cost_per_1000']:,.0f} ({lo.loc[k, 'cost_per_1000']:,.0f}–"
                    f"{hi.loc[k, 'cost_per_1000']:,.0f})"})
    t = pd.DataFrame(rows)
    cols = [ui.Col("model", "Model", "strong_nowrap"),
            ui.Col("auc", ctx.t("Ranking accuracy (95%)", "ROC-AUC (95% CI)"), "nowrap"),
            ui.Col("brier", ctx.t("Prediction error (Brier)", "Brier"), "nowrap"),
            ui.Col("reliab", ctx.t("Predicted vs actual", "Mean PD vs observed"), "nowrap"),
            ui.Col("caught", "Defaults caught", "pct"),
            ui.Col("flagged", ctx.t("Flagged", "Flagged share"), "pct"),
            ui.Col("cost", "Cost / 1,000 (95%)", "nowrap")]
    if ctx.analyst:
        t["slope"] = [f"{m.loc[k, 'calibration_slope']:.2f}" for k in models]
        t["icpt"] = [f"{m.loc[k, 'calibration_intercept']:+.2f}" for k in models]
        cols[4:4] = [ui.Col("slope", "Cal. slope", "nowrap"), ui.Col("icpt", "Cal. intercept", "nowrap")]
    ui.table(t, cols, caption=ctx.t("Higher ranking accuracy and lower prediction error and cost are better. "
                                    "“Cost per 1,000” counts missed defaults and wrongly flagged good customers "
                                    "in units of the margin on one good customer.",
                                    "Cost per 1,000 = 1000 × (L·FN + P·FP)/n at t*."))


def _paired(ctx, paired, names) -> None:
    if paired is None or paired.empty:
        return
    ui.section(ctx.t("Are the differences real?", "Paired bootstrap differences (A − B)"),
               ctx.t("The same resampled customers are scored by both models, so these ranges show whether one model "
                     "is genuinely better or the gap could be chance.", "Same bootstrap indices for both models."))
    label = {"roc_auc": "Ranking accuracy", "brier": "Prediction error", "cost_per_1000": "Cost per 1,000"}
    rows = []
    for r in paired.itertuples():
        clear = r.ci_low > 0 or r.ci_high < 0
        better_is_high = r.metric == "roc_auc"
        winner = (r.model_a if (r.difference > 0) == better_is_high else r.model_b) if clear else None
        fmt = (lambda v: f"{v * 100:+.1f} pts") if r.metric == "roc_auc" else (
            (lambda v: f"{v:+.4f}") if r.metric == "brier" else (lambda v: f"{v:+,.0f}"))
        rows.append({"pair": f"{names.get(r.model_a, r.model_a)} vs {names.get(r.model_b, r.model_b)}",
                     "metric": label.get(r.metric, r.metric), "diff": fmt(r.difference),
                     "ci": f"{fmt(r.ci_low)} to {fmt(r.ci_high)}",
                     "verdict": ("pass", f"{names.get(winner, winner)} better") if clear else
                     ("neutral", "No clear difference")})
    ui.table(pd.DataFrame(rows), [ui.Col("pair", "Models", "strong_nowrap"), ui.Col("metric", "Measure"),
                                  ui.Col("diff", "Difference", "nowrap"), ui.Col("ci", "95% range", "muted_nowrap"),
                                  ui.Col("verdict", "Reading", "badge")])


def _cv_table(ctx, cv, primary) -> None:
    t = cv.copy()
    t["name"] = [model_name(ctx, k) + (" · primary" if k == primary else "") for k in t["model"]]
    t["auc"] = [f"{a:.3f} ± {s:.3f}" for a, s in zip(t["roc_auc_mean"], t["roc_auc_std"])]
    t["brier"] = [f"{a:.4f} ± {s:.4f}" for a, s in zip(t["brier_mean"], t["brier_std"])]
    ui.table(t, [ui.Col("name", "Model", "strong"), ui.Col("auc", "Ranking accuracy (AUC), 5 folds", "nowrap"),
                 ui.Col("brier", "Prediction error (Brier)", "nowrap")])


def _cv_vs_test(ctx: Context, cv, m, models, names) -> None:
    ui.section(ctx.t("Did the models hold up on new customers?", "Cross-validation vs Test"),
               ctx.t("A model that does much worse on new customers than during building has learned noise. "
                     "A small drop is normal.", "Train 5-fold CV mean ± SD against Test ROC-AUC."))
    rows = []
    for k in models:
        c = cv[cv["model"] == k]
        if c.empty:
            continue
        a_cv, a_t = float(c["roc_auc_mean"].iloc[0]), float(m.loc[k, "roc_auc"])
        drop = a_cv - a_t
        rows.append({"model": names[k], "cv": f"{a_cv:.3f} ± {float(c['roc_auc_std'].iloc[0]):.3f}",
                     "test": f"{a_t:.3f}", "drop": f"{drop * 100:+.1f} pts".replace("+", "−", 1) if drop > 0
                     else f"+{-drop * 100:.1f} pts",
                     "reading": ("pass", "Held up") if drop < 0.03 else ("warning", "Noticeable drop")})
    ui.table(pd.DataFrame(rows), [ui.Col("model", "Model", "strong"),
                                  ui.Col("cv", "While building (5-fold)", "nowrap"),
                                  ui.Col("test", "On new customers", "nowrap"), ui.Col("drop", "Change", "nowrap"),
                                  ui.Col("reading", "Reading", "badge")])


def _ratio(frozen: dict) -> str:
    st_ = frozen.get("settings", {})
    loss, margin = st_.get("loss", 5.0), st_.get("margin", 1.0)
    return f"{loss / margin:g}"
