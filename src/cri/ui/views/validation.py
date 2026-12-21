"""Model Validation (Analyst tools).

Cross-validation folds, ROC and precision-recall curves, calibrator selection, model
internals (coefficients, scorecard points, importance), the threshold check and the frozen
run's lineage.
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact, read_json
from cri.ui.views.common import MODEL_NAMES, needs, show_bin, start_page

NAMES = {k: v[1] for k, v in MODEL_NAMES.items()}


def render() -> None:
    ctx, _ = start_page("validation")
    if needs(ctx, "model validation", ["models"]):
        return
    frozen = read_json(ctx, "models/frozen.json") or {}
    tabs = st.tabs(["Cross-validation", "Curves", "Calibration", "Logistic regression", "Scorecard",
                    "LightGBM", "Risk limit", "Frozen run"])
    with tabs[0]:
        _cv(ctx)
    with tabs[1]:
        _curves(ctx)
    with tabs[2]:
        _calibration(ctx)
    with tabs[3]:
        _logistic(ctx)
    with tabs[4]:
        _scorecard(ctx)
    with tabs[5]:
        _lightgbm(ctx)
    with tabs[6]:
        _threshold(ctx)
    with tabs[7]:
        _frozen(ctx, frozen)


def _cv(ctx: Context) -> None:
    folds = read_artefact(ctx, "models/cv_folds.parquet")
    summary = read_artefact(ctx, "models/cv_summary.parquet")
    if folds is None:
        return
    ui.section("5-fold cross-validation on Train", "Stored stratified folds (seed 42). Logistic preprocessing "
                                                  "(capping, median imputation, scaling) and scorecard binning are "
                                                  "refitted inside each fold; LightGBM handles empty values natively.")
    f = folds.assign(model_name=folds["model"].map(NAMES))
    pts = alt.Chart(f).mark_point(filled=True, size=80).encode(
        x=alt.X("fold:O", title="Fold"), y=alt.Y("roc_auc:Q", title="ROC-AUC", scale=alt.Scale(zero=False),
                                                 axis=alt.Axis(grid=True, format=".3f")),
        color=alt.Color("model_name:N", title=None, scale=alt.Scale(range=theme.SERIES[:3]),
                        legend=alt.Legend(orient="top")),
        shape=alt.Shape("model_name:N", legend=None),
        tooltip=["model_name:N", "fold:O", alt.Tooltip("roc_auc:Q", format=".4f"), alt.Tooltip("brier:Q", format=".4f")])
    line = alt.Chart(f).mark_line(strokeWidth=1, opacity=0.5).encode(x="fold:O", y="roc_auc:Q",
                                                                      color="model_name:N")
    left, right = st.columns([3, 2], gap="large")
    with left:
        theme.chart(alt.layer(line, pts).properties(height=260), key="val_folds")
    with right:
        if summary is not None:
            s = summary.assign(Model=summary["model"].map(NAMES))
            st.dataframe(s[["Model", "roc_auc_mean", "roc_auc_std", "brier_mean", "brier_std"]].rename(columns={
                "roc_auc_mean": "AUC mean", "roc_auc_std": "AUC SD", "brier_mean": "Brier mean", "brier_std": "Brier SD"}),
                hide_index=True, width="stretch",
                column_config={c: st.column_config.NumberColumn(format="%.4f")
                               for c in ("AUC mean", "AUC SD", "Brier mean", "Brier SD")})
            ui.note("The primary model is the one with the highest mean CV AUC; Test is not used to choose.")


def _curves(ctx: Context) -> None:
    curves = read_artefact(ctx, "evaluation/curves.parquet")
    if curves is None:
        needs(ctx, "Test curves", ["evaluation"])
        return
    left, right = st.columns(2, gap="large")
    with left:
        ui.section("ROC (Test)")
        theme.chart(charts.roc_chart(curves, NAMES), key="val_roc")
    with right:
        ui.section("Precision-recall (Test)", "Dashed line: the Test default rate (a random model's precision).")
        pr = curves[curves["curve"] == "pr"].assign(model_name=lambda d: d["model"].map(NAMES))
        if pr.empty:
            ui.note("No precision-recall curve was saved.")
            return
        base_rate = read_artefact(ctx, "evaluation/test_metrics.parquet")
        rate = float(base_rate[base_rate["metric"] == "observed_rate"]["value"].iloc[0]) if base_rate is not None else None
        lines = alt.Chart(pr).mark_line(strokeWidth=2).encode(
            x=alt.X("x:Q", title="Recall", axis=alt.Axis(format=".0%")),
            y=alt.Y("y:Q", title="Precision", axis=alt.Axis(format=".0%", grid=True), scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("model_name:N", title=None, scale=alt.Scale(range=theme.SERIES[:3])),
            tooltip=["model_name:N", alt.Tooltip("x:Q", title="Recall", format=".1%"),
                     alt.Tooltip("y:Q", title="Precision", format=".1%")])
        layers = [lines]
        if rate is not None:
            layers.insert(0, alt.Chart(pd.DataFrame({"y": [rate]})).mark_rule(
                strokeDash=[4, 3], color=theme.INK_FAINT).encode(y="y:Q"))
        theme.chart(alt.layer(*layers).properties(height=300), key="val_pr")


def _calibration(ctx: Context) -> None:
    choice = read_artefact(ctx, "models/calibration_choice.parquet")
    metrics = read_artefact(ctx, "evaluation/test_metrics.parquet")
    rel = read_artefact(ctx, "evaluation/reliability.parquet")
    ui.section("Calibrator selection (Calibration partition)",
               "5-fold CV Brier inside the Calibration partition; the simplest method within 1% of the best wins "
               "(identity, then Platt, then isotonic).")
    if choice is not None:
        c = choice.assign(Model=choice["model"].map(NAMES))
        st.dataframe(c[["Model", "method", "brier_cv", "log_loss_cv", "chosen"]].rename(columns={
            "method": "Method", "brier_cv": "Brier (CV)", "log_loss_cv": "Log loss (CV)", "chosen": "Chosen"}),
            hide_index=True, width="stretch",
            column_config={"Brier (CV)": st.column_config.NumberColumn(format="%.5f"),
                           "Log loss (CV)": st.column_config.NumberColumn(format="%.5f")})
    if metrics is not None:
        m = metrics.pivot_table(index="model", columns="metric", values="value")
        t = pd.DataFrame({"model": [NAMES[k] for k in m.index],
                          "icpt": [f"{v:+.3f}" for v in m["calibration_intercept"]],
                          "slope": [f"{v:.3f}" for v in m["calibration_slope"]],
                          "mean": [ui.fmt_pct(v, 2) for v in m["mean_pd"]],
                          "obs": [ui.fmt_pct(v, 2) for v in m["observed_rate"]]})
        ui.section("Calibration on Test", "Logistic recalibration of the outcome on logit(PD): intercept 0 and "
                                          "slope 1 mean perfectly calibrated.")
        ui.table(t, [ui.Col("model", "Model", "strong"), ui.Col("icpt", "Intercept", "nowrap"),
                     ui.Col("slope", "Slope", "nowrap"), ui.Col("mean", "Mean PD", "nowrap"),
                     ui.Col("obs", "Observed rate", "nowrap")])
    if rel is not None:
        theme.chart(charts.reliability_chart(rel, NAMES), key="val_rel")


def _logistic(ctx: Context) -> None:
    coef = read_artefact(ctx, "models/logistic_coefficients.parquet")
    if coef is None:
        return
    ui.section("Coefficients (standardised inputs, one-hot categories)",
               "L2-penalised; C chosen by CV log loss. Signs describe association given the other inputs; "
               "correlated inputs share weight, so single coefficients are not effects.")
    c = coef[coef["term"] != "intercept"].copy() if "intercept" in set(coef["term"]) else coef.copy()
    c["abs"] = c["coefficient"].abs()
    c = c.sort_values("abs", ascending=False).head(25)
    bars = alt.Chart(c).mark_bar(height={"band": 0.6}, cornerRadiusEnd=3).encode(
        y=alt.Y("term:N", sort=c["term"].tolist(), title=None, axis=alt.Axis(labelLimit=280)),
        x=alt.X("coefficient:Q", title="Coefficient (log-odds per SD or vs reference)", axis=alt.Axis(grid=True)),
        color=alt.condition("datum.coefficient > 0", alt.value(theme.RISK["higher"]["color"]),
                            alt.value(theme.RISK["lower"]["color"])),
        tooltip=["term:N", alt.Tooltip("coefficient:Q", format="+.4f")])
    theme.chart(bars.properties(height=max(240, 22 * len(c) + 40)), key="val_coef")


def _scorecard(ctx: Context) -> None:
    pts = read_artefact(ctx, "models/scorecard_points.parquet")
    sel = read_artefact(ctx, "models/scorecard_selection.parquet")
    if pts is None:
        return
    ui.section("Points table", "WoE = ln(%good / %bad) with +0.5 smoothing; 600 points at odds 50:1, 20 points to "
                               "double the odds. Every coefficient is negative on WoE, so better groups get more "
                               "points.")
    feats = list(dict.fromkeys(pts["feature"]))
    pick = st.selectbox("Characteristic", feats, format_func=ctx.ds.label_of, key="val_sc")
    p = pts[pts["feature"] == pick].sort_values("order").copy()
    p["bin"] = [show_bin(ctx, pick, b) for b in p["bin"]]
    left, right = st.columns([3, 2], gap="large")
    with left:
        bars = alt.Chart(p).mark_bar(height={"band": 0.6}, cornerRadiusEnd=3, color=theme.SERIES[0]).encode(
            y=alt.Y("bin:N", sort=p["bin"].tolist(), title=None, axis=alt.Axis(labelLimit=220)),
            x=alt.X("points:Q", title="Points", axis=alt.Axis(grid=True)),
            tooltip=["bin:N", alt.Tooltip("woe:Q", format="+.3f"), alt.Tooltip("points:Q", format=".1f")])
        theme.chart(bars.properties(height=max(160, 28 * len(p) + 40)), key=f"val_sc_{pick}")
    with right:
        st.dataframe(p[["bin", "woe", "points"]].rename(columns={"bin": "Bin", "woe": "WoE", "points": "Points"}),
                     hide_index=True, width="stretch",
                     column_config={"WoE": st.column_config.NumberColumn(format="%+.3f"),
                                    "Points": st.column_config.NumberColumn(format="%.1f")})
    if sel is not None:
        st.html('<div class="cri-sub">Characteristic selection</div>')
        st.dataframe(sel.assign(label=sel["feature"].map(ctx.ds.label_of))[
            ["label", "information_value", "used", "reason"]].rename(columns={
                "label": "Characteristic", "information_value": "IV", "used": "Used", "reason": "Reason"}),
            hide_index=True, width="stretch", height=320,
            column_config={"IV": st.column_config.NumberColumn(format="%.3f")})


def _lightgbm(ctx: Context) -> None:
    gain = read_artefact(ctx, "models/lightgbm_gain.parquet")
    imp = read_artefact(ctx, "explain/importance.parquet")
    ui.section("Feature importance", "Gain: total loss reduction from splits on the feature. Mean |SHAP|: average "
                                     "absolute TreeSHAP contribution across all scored accounts (log-odds).")
    left, right = st.columns(2, gap="large")
    for col, data, value, title, key in ((left, gain, "gain", "Total gain", "val_gain"),
                                         (right, imp, "mean_abs_contribution", "Mean |SHAP|", "val_shap")):
        with col:
            if data is None:
                ui.note(f"{title} was not saved.")
                continue
            d = data.sort_values(value, ascending=False).head(15).assign(label=lambda x: x["feature"].map(
                ctx.ds.label_of))
            bars = alt.Chart(d).mark_bar(height={"band": 0.6}, cornerRadiusEnd=3, color=theme.SERIES[0]).encode(
                y=alt.Y("label:N", sort=d["label"].tolist(), title=None, axis=alt.Axis(labelLimit=220)),
                x=alt.X(f"{value}:Q", title=title, axis=alt.Axis(grid=True)),
                tooltip=["label:N", "feature:N", alt.Tooltip(f"{value}:Q", format=",.4f")])
            theme.chart(bars.properties(height=420), key=key)


def _threshold(ctx: Context) -> None:
    chk = read_artefact(ctx, "models/threshold_check.parquet")
    if chk is None:
        return
    ui.section("Risk limit t* = P / (P + L), verified on Threshold-validation",
               "The analytic limit is kept unless the check partition shows it is clearly wrong; the empirical "
               "minimum is reported for transparency, not used to tune.")
    t = chk.assign(Model=chk["model"].map(NAMES))
    st.dataframe(t[["Model", "risk_limit", "cost_at_limit", "best_limit_on_partition", "best_cost", "flagged_share",
                    "defaults_caught_share"]].rename(columns={
                        "risk_limit": "t*", "cost_at_limit": "Cost at t*", "best_limit_on_partition": "Empirical best",
                        "best_cost": "Cost at best", "flagged_share": "Flagged", "defaults_caught_share": "Caught"}),
                 hide_index=True, width="stretch",
                 column_config={"t*": st.column_config.NumberColumn(format="%.4f"),
                                "Cost at t*": st.column_config.NumberColumn(format="%.1f"),
                                "Cost at best": st.column_config.NumberColumn(format="%.1f"),
                                "Flagged": st.column_config.NumberColumn(format="%.3f"),
                                "Caught": st.column_config.NumberColumn(format="%.3f")})


def _frozen(ctx: Context, frozen: dict) -> None:
    ui.section("Frozen run", "The bundle is saved with joblib and its SHA-256 is checked every time it is loaded. "
                             "The Test partition is read once per run; a second evaluation is refused.")
    if not frozen:
        ui.note("No frozen run.")
        return
    s = frozen.get("settings", {})
    ev = ctx.stage("evaluation") or {}
    ui.key_values({"Run ID": frozen.get("run_id", ""), "Bundle SHA-256": frozen.get("bundle_sha256", ""),
                   "Primary model": NAMES.get(frozen.get("primary_model"), ""),
                   "Risk limit": str(frozen.get("risk_limit")), "Loss : margin": f"{s.get('loss')} : {s.get('margin')}",
                   "Logistic C": str(s.get("logistic_C")), "LightGBM rounds": str(s.get("lightgbm_rounds")),
                   "Split SHA-256": s.get("split_sha256", ""), "Feature build": s.get("feature_build_id", ""),
                   "Test evaluated": str(ev.get("evaluated_at", ev.get("finished_at", "not yet")))})
    with st.expander("LightGBM parameters"):
        st.json(s.get("lightgbm_params", {}))
