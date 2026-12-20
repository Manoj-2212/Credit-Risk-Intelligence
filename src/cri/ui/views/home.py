"""Home: what this platform is, which data is loaded, and how far the pipeline has run."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui.data import Context, context_or_stop, read_artefact
from cri.ui.registry import CURRENT_PHASE, MODULES, STAGES
from cri.ui.theme import apply_base_style
from cri.ui.views.common import open_page


def render() -> None:
    apply_base_style()
    ctx = context_or_stop()
    open_page(["Overview"], "Credit risk overview",
              "Validation-first default-risk analytics for a credit-card portfolio: data quality, model "
              "comparison, calibration, decision cutoffs and explanations.", ctx)
    _kpis(ctx)

    left, right = st.columns([7, 5], gap="large")
    with left:
        ui.section("Modules", "Eight modules, one question each.")
        _module_table(ctx)
    with right:
        ui.section("Dataset")
        meta = ctx.spec.meta
        ingest = ctx.stage("ingest") or {}
        ui.key_values({
            "Name": ctx.spec.name,
            "Publisher": meta.get("publisher", ""),
            "Licence": meta.get("licence", ""),
            "Population": meta.get("population", ""),
            "Behaviour observed": f"{ctx.spec.periods[-1].month} to {ctx.spec.periods[0].month}"
            if ctx.spec.periods else "",
            "Outcome month": meta.get("target_period", ""),
            "Rows loaded": ui.fmt_int(ingest.get("loaded_rows")) if ingest.get("loaded_rows") else "None yet",
        })
        st.caption("Only existing cardholders appear in this data; there are no rejected applicants, so every "
                   "result describes risk among people the bank already served.")

    ui.section("Pipeline", "The dashboard reads saved outputs only. Each stage runs from the command line, in "
                           "this order.")
    ui.table(_stage_table(ctx), [
        ui.Col("step", "#", "muted"),
        ui.Col("stage", "Stage", "strong"),
        ui.Col("status", "Status", "badge"),
        ui.Col("produces", "Produces", "wrap"),
        ui.Col("command", "Command", "mono"),
        ui.Col("updated", "Last run (UTC)", "muted"),
    ])

    with st.expander("Scope and limitations", expanded=False):
        st.markdown(
            """
- **Demonstration, not production.** No authentication, live monitoring, retraining or regulatory validation.
  It makes no real lending decisions.
- **One bank, one period.** Taiwanese cardholders, April to October 2005. Results do not transfer to other
  lenders, markets or times.
- **Selection bias.** Only existing cardholders appear; reject inference is not possible.
- **No out-of-time validation.** All accounts share the same six-month window.
- **Costs are illustrative.** Expected-cost figures depend on assumptions you set, not on loss data.
- **Explanations are associations, not causes.** The audit of sensitive attributes is not a fairness guarantee.
"""
        )


def _kpis(ctx: Context) -> None:
    ingest = ctx.stage("ingest") or {}
    feats = ctx.stage("features") or {}
    counts = ingest.get("severity_counts") or {}
    checks = sum(counts.values())
    items = [
        ui.Kpi("Rows loaded", ui.fmt_int(ingest.get("loaded_rows")) if ingest.get("loaded_rows") else "None",
               "Raw table in PostgreSQL" if ingest.get("loaded_rows") else "Run the ingestion stage"),
        ui.Kpi("Data checks", f"{counts.get('error', 0)} errors" if checks else "Not run",
               f"{counts.get('warning', 0)} warnings · {counts.get('pass', 0)} passed" if checks else ""),
    ]
    train_rate = "Not run"
    sub = "Run the Train-only analysis"
    if ctx.stage_ready("eda"):
        try:
            k = read_artefact(ctx, "eda/portfolio_kpis.parquet")
        except Exception:
            k = None
        if k is not None and not k.empty:
            row = k.iloc[0]
            train_rate = ui.fmt_pct(row["default_rate"])
            sub = f"95% CI {ui.fmt_ci(row['ci_low'], row['ci_high'])}"
    items.append(ui.Kpi("Train default rate", train_rate, sub))
    items.append(ui.Kpi("Features", f"{len(feats.get('s1', []))}" if feats else "Not built",
                        f"{len(feats.get('s0', []))} profile-only (S0)" if feats else "Run the feature stage"))
    items.append(ui.Kpi("Models", "Not trained", "No model results exist yet"))
    ui.kpi_strip(items)


def _module_status(ctx: Context, mod) -> tuple[str, str]:
    if all(ctx.stage_ready(k) for k in mod.stages):
        return ("pass", "Available")
    if mod.slug == "portfolio_overview" and ctx.stage_ready("split"):
        return ("info", "Partly available")
    return ("neutral", f"Planned · Phase {mod.phase}")


def _module_table(ctx: Context) -> None:
    rows = []
    for mod in MODULES:
        link = (f'<a class="cri-link" href="./{ui.escape(mod.slug)}" target="_self">{ui.escape(mod.title)}</a>'
                f'<div class="cri-caption" style="margin:0.1rem 0 0 0">{ui.escape(mod.question)}</div>')
        rows.append({"n": f"{mod.number:02d}", "module": link, "area": mod.section,
                     "status": _module_status(ctx, mod)})
    ui.table(pd.DataFrame(rows), [
        ui.Col("n", "#", "muted"),
        ui.Col("module", "Module", "html"),
        ui.Col("area", "Area", "muted"),
        ui.Col("status", "Status", "badge"),
    ])


def _stage_table(ctx: Context) -> pd.DataFrame:
    rows = []
    for i, stage in enumerate(STAGES.values(), start=1):
        rec = ctx.stage(stage.key)
        if rec is None:
            status = ("warning", "Not run") if stage.phase <= CURRENT_PHASE else ("neutral", f"Phase {stage.phase}")
        elif rec.get("status") == "failed":
            status = ("error", "Failed")
        else:
            status = ("pass", "Done")
        updated = (rec or {}).get("updated_at", "")
        rows.append({"step": str(i), "stage": stage.label, "status": status, "produces": stage.produces,
                     "command": stage.command if stage.phase <= CURRENT_PHASE else "—",
                     "updated": updated[:16].replace("T", " ") if updated else "—"})
    return pd.DataFrame(rows)
