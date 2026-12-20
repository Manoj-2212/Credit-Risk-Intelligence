"""Home: what this platform is, which data is loaded, and how far the pipeline has run."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from p2plus.ui import components as ui
from p2plus.ui.data import Context, context_or_stop
from p2plus.ui.registry import MODULES, STAGES
from p2plus.ui.theme import apply_base_style
from p2plus.ui.views.common import data_notice


def render() -> None:
    apply_base_style()
    ctx = context_or_stop()
    ui.page_header(None, "Credit risk overview",
                   "Validation-first default-risk analytics for a credit-card portfolio: data quality, "
                   "model comparison, calibration, decision cutoffs and explanations.")
    data_notice(ctx)

    ui.section("Dataset")
    meta = ctx.spec.meta
    ingest = ctx.stage("ingest") or {}
    left, right = st.columns(2, gap="large")
    with left:
        ui.key_values({
            "Name": ctx.spec.name,
            "Publisher": meta.get("publisher", ""),
            "Licence": meta.get("licence", ""),
            "Population": meta.get("population", ""),
        })
    with right:
        ui.key_values({
            "Behaviour observed": f"{ctx.spec.periods[-1].month} to {ctx.spec.periods[0].month}"
            if ctx.spec.periods else "",
            "Outcome month": meta.get("target_period", ""),
            "Rows loaded": ui.fmt_int(ingest.get("loaded_rows")) if ingest.get("loaded_rows") else "None yet",
        })
    st.caption("Only existing cardholders appear in this data; there are no rejected applicants, so every result "
               "describes risk among people the bank already served.")

    ui.section("Pipeline status", "The dashboard reads saved outputs only. Each stage runs from the command line.")
    st.dataframe(_stage_table(ctx), hide_index=True, width="stretch", column_config={
        "Stage": st.column_config.TextColumn(width="small"),
        "Status": st.column_config.TextColumn(width="small"),
        "Produces": st.column_config.TextColumn(width="large"),
        "Command": st.column_config.TextColumn(width="medium"),
    })

    ui.section("Modules", "Eight modules, one question each.")
    cols = st.columns(4)
    for i, mod in enumerate(MODULES):
        ready = all(ctx.stage_ready(k) for k in mod.stages)
        partial = mod.slug == "portfolio_overview" and ctx.stage_ready("split")
        status = "Available" if ready else ("Partly available" if partial else f"Planned · Phase {mod.phase}")
        sev = "pass" if ready else ("info" if partial else "neutral")
        with cols[i % 4].container(border=True, height="stretch"):
            try:
                st.page_link(f"modules/{mod.number:02d}_{mod.slug}.py", label=mod.title, icon=mod.icon)
            except StreamlitAPIException:  # page rendered outside the navigation (tests)
                st.markdown(f"**{mod.title}**")
            st.html(f'<p class="p2-caption" style="min-height:2.6em">{ui.escape(mod.question)}</p>'
                    f"{ui.badge(sev, status)}")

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


def _stage_table(ctx: Context) -> pd.DataFrame:
    rows = []
    for stage in STAGES.values():
        rec = ctx.stage(stage.key)
        if rec is None:
            status = "Not run" if stage.phase == 1 else f"Phase {stage.phase}"
        else:
            status = "Failed" if rec.get("status") == "failed" else "Done"
        rows.append({"Stage": stage.label, "Status": status, "Produces": stage.produces,
                     "Command": stage.command if stage.phase == 1 else "Built in Phase " + str(stage.phase)})
    return pd.DataFrame(rows)
