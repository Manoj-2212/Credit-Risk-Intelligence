"""Features and Leakage (Analyst tools).

The feature catalogue and its SQL, the partitions and folds, which pipeline stage read
which partition, the lineage hashes that tie results to data, and the leakage controls
with the automated tests that enforce them.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import needs, start_page

PART_ORDER = ["train", "calibration", "threshold", "test"]
PART_USE = {"train": "Analysis, feature binning, model fitting, 5-fold CV",
            "calibration": "Choosing and fitting the calibrator",
            "threshold": "Verifying the risk limit",
            "test": "Final evaluation, read once per frozen run"}


def render() -> None:
    ctx, _ = start_page("features")
    if needs(ctx, "the feature catalogue", ["features"]):
        return
    tabs = st.tabs(["Feature catalogue", "Partitions", "Data access by stage", "Leakage controls", "Lineage"])
    with tabs[0]:
        _catalogue(ctx)
    with tabs[1]:
        _partitions(ctx)
    with tabs[2]:
        _access(ctx)
    with tabs[3]:
        _controls(ctx)
    with tabs[4]:
        _lineage(ctx)


def _catalogue(ctx: Context) -> None:
    cat = read_artefact(ctx, "features/feature_catalog.parquet")
    if cat is None:
        return
    ui.section("Feature catalogue", f"{len(cat)} model inputs built in PostgreSQL from {ctx.ds.raw_table}. "
                                    "S0 = profile-only set; S1 = primary set used by every model.")
    view = cat.copy()
    view.insert(1, "label", view["feature"].map(ctx.ds.label_of))
    if "missing_share" in view:
        view["missing_share"] = view["missing_share"] * 100
    st.dataframe(view, hide_index=True, width="stretch", height=440,
                 column_config={"missing_share": st.column_config.NumberColumn("Missing %", format="%.1f%%"),
                                "label": "Business label"})
    sql = ctx.base / "features" / "feature_views.sql"
    if sql.is_file():
        with st.expander("Feature SQL (exact text whose SHA-256 is recorded)", icon=":material/code:"):
            st.code(sql.read_text(encoding="utf-8"), language="sql")


def _partitions(ctx: Context) -> None:
    parts = read_artefact(ctx, "split/partition_summary.parquet")
    folds = read_artefact(ctx, "split/fold_summary.parquet")
    split = ctx.stage("split") or {}
    if parts is None:
        needs(ctx, "partitions", ["split"])
        return
    ui.section("Partitions", f"Stratified on the outcome, seed {split.get('seed', '—')}, stored in PostgreSQL and "
                             "hashed. Rows without a known outcome are scored but never assigned.")
    p = parts.set_index("partition").reindex([x for x in PART_ORDER if x in set(parts["partition"])]).reset_index()
    p["use"] = p["partition"].map(PART_USE)
    ui.table(p, [ui.Col("partition", "Partition", "strong"), ui.Col("rows", "Rows", "int"),
                 ui.Col("share", "Share", "share"), ui.Col("bads", "Defaults", "int"),
                 ui.Col("bad_rate", "Default rate", "pct"), ui.Col("use", "Used for", "muted")])
    if folds is not None:
        st.html('<div class="cri-sub">Cross-validation folds inside Train</div>')
        ui.table(folds, [ui.Col("cv_fold", "Fold", "strong"), ui.Col("rows", "Rows", "int"),
                         ui.Col("bads", "Defaults", "int"), ui.Col("bad_rate", "Default rate", "pct")])


def _access(ctx: Context) -> None:
    ui.section("Which stage read which partition",
               "Recorded by each stage in the manifest. Labelled rows are only ever read through the partition guard, "
               "which refuses Test unless the call is the final evaluation and logs every request to "
               "meta.partition_access_log.")
    rows = []
    for key, label in (("eda", "Customer groups"), ("analysis", "Risk-factor analysis"), ("models", "Model training"),
                       ("evaluation", "Final evaluation"), ("explain", "Scores and explanations"),
                       ("monitoring", "Monitoring")):
        rec = ctx.stage(key)
        if not rec:
            rows.append({"stage": label, "reads": "Not run", "when": ""})
            continue
        reads = rec.get("partitions_read") or rec.get("partitions")
        if key in ("explain", "monitoring"):
            text = "Features of all accounts, no outcomes (plus saved Test results for monitoring)"
        else:
            text = ", ".join(reads) if reads else "—"
        rows.append({"stage": label, "reads": text, "when": str(rec.get("updated_at", ""))[:19].replace("T", " ")})
    ui.table(pd.DataFrame(rows), [ui.Col("stage", "Stage", "strong"), ui.Col("reads", "Labelled data read", "wrap"),
                                  ui.Col("when", "Last run (UTC)", "muted_nowrap")])


def _controls(ctx: Context) -> None:
    ui.section("Leakage controls and the tests that enforce them")
    controls = [
        ("Features never read the outcome or sensitive columns",
         "test_feature_sql_never_reads_label_or_sensitive_columns; test_features_do_not_depend_on_labels"),
        ("SQL features match an independent pandas recomputation", "test_sql_features_match_independent_pandas_recomputation"),
        ("Descriptive analysis uses Train only", "test_eda_uses_train_only"),
        ("Test is refused outside the final evaluation and every access is logged",
         "test_partition_guard_refuses_test_and_logs"),
        ("Test is evaluated once per frozen run; a tampered bundle is refused",
         "test_full_pipeline_and_single_use_test"),
        ("Rows with an unknown outcome are scored but never labelled or split",
         "test_unknown_outcomes_are_scored_but_never_labelled"),
        ("Uploads cannot overwrite the reference dataset or each other", "test_upload_is_isolated_and_switchable"),
        ("Training is reproducible (same folds, same results)", "test_model_training_is_reproducible"),
        ("Re-ingesting invalidates the split and everything after it",
         "test_split_is_stored_hashed_and_invalidated_by_reingest; test_reingest_drops_stale_feature_objects"),
    ]
    ui.table(pd.DataFrame(controls, columns=["control", "test"]),
             [ui.Col("control", "Control", "wrap"), ui.Col("test", "Automated test", "mono")])
    if ctx.ds.kind == "uploaded":
        cfg = ctx.ds.config or {}
        excluded = [c for c in cfg.get("columns", []) if c.get("role") == "sensitive"]
        ui.note("For this upload, columns recorded after the outcome must be set to “Do not use” on the Datasets "
                "page. Sensitive columns kept for audit: "
                + (", ".join(c["source"] for c in excluded) if excluded else "none") + ".")
    else:
        ui.note("For UCI, sex and age are marked sensitive in the specification and are never model inputs. "
                "Repayment status, bills and payments come only from April to September 2005; the outcome is "
                "default in October 2005.")


def _lineage(ctx: Context) -> None:
    ui.section("Lineage", "Each result records the identifiers of the data it was built from, so a changed input "
                          "invalidates everything downstream.")
    out = {}
    for key, fields in (("ingest", ("run_id", "source_sha256", "spec_sha256")), ("split", ("split_id", "sha256")),
                        ("features", ("build_id", "sql_sha256")), ("models", ("run_id", "bundle_sha256")),
                        ("evaluation", ("run_id",))):
        rec = ctx.stage(key) or {}
        for f in fields:
            if rec.get(f):
                out[f"{key} · {f}"] = str(rec[f])
    ui.key_values(out)
