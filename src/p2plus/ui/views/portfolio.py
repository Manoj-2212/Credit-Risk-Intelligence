"""Module 2: Portfolio Overview. In Phase 1 only the partition panel is available;
segment default rates with intervals arrive with the Train-only EDA in Phase 2."""

from __future__ import annotations

import streamlit as st

from p2plus.ui import components as ui
from p2plus.ui.data import read_artefact
from p2plus.ui.views.common import start_page

PARTITION_LABELS = {"train": "Train", "calibration": "Calibration", "threshold": "Threshold-validation",
                    "test": "Test"}
PARTITION_JOBS = {
    "train": "Cross-validation, model choice, binning, final fit",
    "calibration": "Choose and fit the probability calibrator",
    "threshold": "Verify the cost-based decision threshold",
    "test": "One final evaluation of everything above",
}


def render() -> None:
    ctx, mod = start_page("portfolio_overview")

    ui.section("Segment default rates", "Default rate by segment with Wilson intervals, computed on Train only.")
    if not ctx.stage_ready("features"):
        ui.empty_state("segment default rates", ["features"],
                       note="Segment analysis uses labels, so it waits until the Train partition and the clean "
                            "feature views exist.")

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
    cols = st.columns(4)
    for col, row in zip(cols, view.itertuples()):
        col.metric(row.partition_label, f"{row.rows:,}", border=True)
        col.caption(f"{row.share:.0%} of rows")

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.dataframe(
            view[["partition_label", "rows", "share", "bads", "bad_rate", "job"]], hide_index=True, width="stretch",
            column_config={
                "partition_label": st.column_config.TextColumn("Partition"),
                "rows": st.column_config.NumberColumn("Rows", format="localized"),
                "share": st.column_config.NumberColumn("Share", format="percent"),
                "bads": st.column_config.NumberColumn("Defaults", format="localized"),
                "bad_rate": st.column_config.NumberColumn("Default rate", format="percent"),
                "job": st.column_config.TextColumn("Its only job", width="large"),
            })
        ui.key_values({"Split SHA-256": split.get("sha256", ""), "Seed": split.get("seed", ""),
                       "CV folds in Train": split.get("cv_folds", "")})
    with right:
        if folds is not None and not folds.empty:
            st.html('<p class="p2-caption" style="margin-top:0"><b>Stratification check.</b> '
                    'Default rate in each Train CV fold.</p>')
            fold_view = folds.assign(fold=folds["cv_fold"] + 1)[["fold", "rows", "bads", "bad_rate"]]
            st.dataframe(fold_view, hide_index=True, width="stretch", column_config={
                "fold": st.column_config.NumberColumn("Fold", width="small"),
                "rows": st.column_config.NumberColumn("Rows", format="localized"),
                "bads": st.column_config.NumberColumn("Defaults", format="localized"),
                "bad_rate": st.column_config.NumberColumn("Default rate", format="percent"),
            })
