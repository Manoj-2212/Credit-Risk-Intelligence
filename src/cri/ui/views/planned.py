"""Modules 3 to 8 before their pipeline stages exist.

Each shows its question, what it will contain and an honest not-available state.
Later phases replace this with the real view for the module."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui.registry import STAGES
from cri.ui.views.common import missing_module, start_page

PLANNED_CONTENT = {
    "model_comparison": [
        "ROC-AUC, Brier score and expected cost per 1,000 accounts, each with a bootstrap interval, for all three models",
        "Paired differences for the pre-registered comparisons (LightGBM vs scorecard, LightGBM vs Logistic "
        "Regression, profile-only vs profile plus behaviour)",
        "Cross-validation mean and spread across seeds; ROC and precision-recall curves",
    ],
    "calibration": [
        "Reliability curves before and after calibration, with Wilson intervals per bin",
        "Calibration intercept and slope, Brier score and log loss with intervals",
        "Why identity, Platt or isotonic calibration was chosen, from the Calibration partition",
    ],
    "cutoff_simulator": [
        "Loss and forgone-margin sliders (illustrative assumptions) and the threshold t* = P / (P + L)",
        "Expected cost and action rate across thresholds on the Threshold-validation partition",
        "A separate, fixed panel with the frozen threshold's Test results",
    ],
    "segments_audit": [
        "Metrics by segment with intervals and small-sample flags",
        "Approval and error rates by sex and age band, which are excluded from model inputs",
        "The limits of the audit, on the page: it is a performance audit, not a fairness guarantee",
    ],
    "drift_stress": [
        "Population Stability Index, Train vs Test, by feature and on the score",
        "Month-over-month stability of inputs across April to September 2005",
        "Simulated population-mix shifts and default-rate stress scenarios. This page does not monitor "
        "temporal drift of model performance",
    ],
    "applicant_explainer": [
        "A cardholder selector over the Test partition",
        "Calibrated probability per model, the decision at the frozen threshold, scorecard points per characteristic",
        "Top three reason codes (points below the maximum) and SHAP contributions for LightGBM",
    ],
}


def render(slug: str) -> None:
    ctx, mod = start_page(slug)
    if missing_module(ctx, mod):
        left, right = st.columns([3, 2], gap="large")
        with left:
            ui.section("What this module will show", aside=f"Planned for Phase {mod.phase}")
            ui.bullet_list(PLANNED_CONTENT.get(slug, []))
        with right:
            ui.section("Pipeline stages it needs")
            rows = []
            for key in mod.stages:
                stage = STAGES[key]
                done = ctx.stage_ready(key)
                rows.append({"stage": stage.label,
                             "status": ("pass", "Done") if done else ("neutral", f"Phase {stage.phase}")})
            ui.table(pd.DataFrame(rows), [ui.Col("stage", "Stage", "strong"), ui.Col("status", "Status", "badge")])
        return
    ui.banner("info", "Output exists.", "The pipeline output exists, but this module's view arrives in a later "
                                         "phase.")
