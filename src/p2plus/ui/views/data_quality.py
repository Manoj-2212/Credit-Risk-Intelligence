"""Module 1: Data Quality. Which columns are unreliable, and what was done about them?"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from p2plus.ingest import DQ_FILES
from p2plus.ui import components as ui
from p2plus.ui import theme
from p2plus.ui.data import Context, read_artefact
from p2plus.ui.views.common import start_page

SEVERITY_ORDER = ["error", "warning", "info", "pass"]
SEVERITY_LABEL = {k: theme.STATUS[k]["label"] for k in SEVERITY_ORDER}


def render() -> None:
    ctx, mod = start_page("data_quality")
    ingest = ctx.stage("ingest")
    if not ingest:
        ui.empty_state("data-quality results", ["ingest"],
                       note="Use --synthetic to try the platform before the UCI file is downloaded.")
        return
    try:
        findings = read_artefact(ctx, DQ_FILES["findings"])
        profile = read_artefact(ctx, DQ_FILES["profile"])
        codes = read_artefact(ctx, DQ_FILES["codes"])
        recon = read_artefact(ctx, DQ_FILES["reconciliation"])
    except Exception as exc:  # damaged file: show a useful error, not a traceback
        ui.error_state("Data-quality results", exc)
        return
    if findings is None:
        ui.empty_state("data-quality findings", ["ingest"])
        return

    _kpis(ingest, findings, recon)
    tabs = st.tabs(["Findings", "Column profile", "Coded values", "Load reconciliation", "How to read this page"])
    with tabs[0]:
        _findings(findings)
    with tabs[1]:
        _profile(ctx, profile)
    with tabs[2]:
        _codes(ctx, codes)
    with tabs[3]:
        _reconciliation(recon, ingest)
    with tabs[4]:
        _guide()


# --------------------------------------------------------------------------------
def _kpis(ingest: dict, findings: pd.DataFrame, recon: pd.DataFrame | None) -> None:
    counts = findings["severity"].value_counts()
    loaded = ingest.get("loaded_rows")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rows loaded", ui.fmt_int(loaded) if loaded is not None else "None", border=True,
              help="Rows written to the raw table in PostgreSQL by the last ingestion run.")
    if recon is not None and bool(recon["matches"].all()):
        c1.caption("Reconciled with the source file")
    elif loaded is None:
        c1.caption("Nothing loaded: blocking findings")
    c2.metric("Blocking errors", int(counts.get("error", 0)), border=True,
              help="Any error stops the load. Nothing is dropped or repaired silently.")
    c3.metric("Warnings", int(counts.get("warning", 0)), border=True,
              help="Need a recorded decision; they do not block loading.")
    c4.metric("Checks passed", f"{int(counts.get('pass', 0))} of {len(findings)}", border=True,
              help="Every check that ran, including those that found nothing.")


def _findings(findings: pd.DataFrame) -> None:
    ui.section("Decision log", "Every check that ran on the last load, with its count, treatment and reason.")
    available = [s for s in SEVERITY_ORDER if (findings["severity"] == s).any()]
    default = [s for s in available if s != "pass"] or available
    chosen = st.pills("Severity", available, selection_mode="multi", default=default,
                      format_func=lambda s: f"{SEVERITY_LABEL[s]} ({int((findings['severity'] == s).sum())})",
                      key="dq_severity")
    view = findings[findings["severity"].isin(chosen or [])].copy()
    if view.empty:
        st.info("No findings match the selected severities.", icon=":material/filter_alt_off:")
        return
    view["order"] = view["severity"].map({s: i for i, s in enumerate(SEVERITY_ORDER)})
    view = view.sort_values(["order", "check_id", "column"], na_position="first")
    view["severity"] = view["severity"].map(SEVERITY_LABEL)
    view["column"] = view["column"].fillna("(whole table)")
    st.dataframe(
        view[["severity", "title", "column", "affected_rows", "share", "detail", "treatment", "reason"]],
        hide_index=True, width="stretch",
        column_config={
            "severity": st.column_config.TextColumn("Severity", width="small"),
            "title": st.column_config.TextColumn("Check", width="medium"),
            "column": st.column_config.TextColumn("Column", width="small"),
            "affected_rows": st.column_config.NumberColumn("Rows", format="localized", width="small"),
            "share": st.column_config.NumberColumn("Share", format="percent", width="small"),
            "detail": st.column_config.TextColumn("Detail", width="medium"),
            "treatment": st.column_config.TextColumn("Treatment", width="medium"),
            "reason": st.column_config.TextColumn("Reason", width="large"),
        },
    )


def _profile(ctx: Context, profile: pd.DataFrame | None) -> None:
    if profile is None:
        ui.empty_state("column profile", ["ingest"],
                       note="The profile is skipped when values cannot be converted to their declared types.")
        return
    ui.section("Column profile", "Label-free statistics over all rows. Amounts are in NT$ as delivered.")
    roles = sorted(profile["role"].unique())
    chosen = st.pills("Role", roles, selection_mode="multi", default=roles, key="dq_roles")
    view = profile[profile["role"].isin(chosen or [])]
    st.dataframe(
        view[["column", "source_column", "role", "type", "month", "missing_share", "distinct", "min", "median",
              "max", "negative_share", "undocumented_share", "description"]],
        hide_index=True, width="stretch",
        column_config={
            "column": st.column_config.TextColumn("Column"),
            "source_column": st.column_config.TextColumn("Source name"),
            "role": st.column_config.TextColumn("Role", width="small"),
            "type": st.column_config.TextColumn("Type", width="small"),
            "month": st.column_config.TextColumn("Month", width="small"),
            "missing_share": st.column_config.NumberColumn("Missing", format="percent", width="small"),
            "distinct": st.column_config.NumberColumn("Distinct", format="localized", width="small"),
            "min": st.column_config.NumberColumn("Min", format="localized"),
            "median": st.column_config.NumberColumn("Median", format="localized"),
            "max": st.column_config.NumberColumn("Max", format="localized"),
            "negative_share": st.column_config.NumberColumn("Negative", format="percent", width="small"),
            "undocumented_share": st.column_config.NumberColumn("Undocumented", format="percent", width="small"),
            "description": st.column_config.TextColumn("Description", width="large"),
        },
    )
    st.caption("Sensitive columns are profiled here for data quality only; they are excluded from model inputs "
               "and used in the performance audit.")


def _codes(ctx: Context, codes: pd.DataFrame | None) -> None:
    if codes is None or codes.empty:
        ui.empty_state("coded-value frequencies", ["ingest"])
        return
    groups = list(dict.fromkeys(codes["group"]))
    labels = {g: g.replace("_", " ").capitalize() for g in groups}
    group = st.segmented_control("Coded field", groups, default=groups[-1] if "repayment_status" not in groups
                                 else "repayment_status", format_func=labels.get, key="dq_code_group")
    if group is None:
        return
    data = codes[codes["group"] == group].copy()
    data["status_label"] = data["status"].str.capitalize()
    if data["month"].notna().any():
        _monthly_code_heatmap(data, labels[group])
    else:
        _code_bars(data, labels[group])
    with st.expander("Table view", expanded=False):
        st.dataframe(data[["column", "month", "code", "label", "status_label", "count", "share"]], hide_index=True,
                     width="stretch", column_config={
                         "status_label": "Status", "share": st.column_config.NumberColumn("Share", format="percent"),
                         "count": st.column_config.NumberColumn("Count", format="localized")})


def _monthly_code_heatmap(data: pd.DataFrame, title: str) -> None:
    ui.section(f"{title}: share of cardholders by code and month",
               "Each column sums to 100%. Undocumented codes are marked; their meaning is an assumption, not a fact.")
    data = data.copy()
    data["code_label"] = data.apply(
        lambda r: f"{int(r['code'])} · {r['label']}", axis=1)
    order = data.sort_values("code")["code_label"].drop_duplicates().tolist()
    months = sorted(data["month"].dropna().unique())
    base = alt.Chart(data).encode(
        x=alt.X("month:O", sort=months, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("code_label:N", sort=order, title=None, axis=alt.Axis(labelLimit=320)),
    )
    cells = base.mark_rect(stroke="#ffffff", strokeWidth=2).encode(
        color=alt.Color("share:Q", title="Share", scale=alt.Scale(range=theme.SEQUENTIAL_BLUE),
                        legend=alt.Legend(format="%", orient="right")),
        tooltip=[alt.Tooltip("column:N", title="Column"), alt.Tooltip("month:O", title="Month"),
                 alt.Tooltip("code_label:N", title="Code"), alt.Tooltip("count:Q", title="Count", format=","),
                 alt.Tooltip("share:Q", title="Share", format=".1%")],
    )
    text = base.mark_text(fontSize=11).encode(
        text=alt.Text("share:Q", format=".1%"),
        color=alt.condition(alt.datum.share > 0.25, alt.value("#ffffff"), alt.value(theme.INK)),
    ).transform_filter(alt.datum.share >= 0.005)
    st.altair_chart((cells + text).properties(height=34 * len(order) + 30), width="stretch")


def _code_bars(data: pd.DataFrame, title: str) -> None:
    ui.section(f"{title}: frequency of each code", "Undocumented codes are kept as delivered and flagged.")
    data = data.copy()
    data["code_label"] = data["code"].astype("Int64").astype(str) + " · " + data["label"]
    chart = alt.Chart(data).mark_bar(cornerRadiusEnd=3, height={"band": 0.7}).encode(
        y=alt.Y("code_label:N", sort=alt.EncodingSortField("code"), title=None, axis=alt.Axis(labelLimit=320)),
        x=alt.X("count:Q", title="Cardholders", axis=alt.Axis(format=",d", grid=True, gridColor=theme.GRID)),
        color=alt.Color("status_label:N", title="Status",
                        scale=alt.Scale(domain=["Documented", "Undocumented", "Unknown"],
                                        range=[theme.SERIES[0], theme.SERIES[1], theme.SERIES[7]]),
                        legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("code_label:N", title="Code"), alt.Tooltip("status_label:N", title="Status"),
                 alt.Tooltip("count:Q", title="Count", format=","),
                 alt.Tooltip("share:Q", title="Share", format=".2%")],
    )
    st.altair_chart(chart.properties(height=44 * len(data) + 40), width="stretch")


def _reconciliation(recon: pd.DataFrame | None, ingest: dict) -> None:
    ui.key_values({
        "Source file": ingest.get("source_file", ""),
        "SHA-256": ingest.get("source_sha256", ""),
        "Specification SHA-256": ingest.get("spec_sha256", ""),
        "Ingestion run": ingest.get("run_id", ""),
    })
    if recon is None:
        ui.empty_state("database reconciliation", ["ingest"],
                       note="The last run stopped before loading, so there is nothing to reconcile.")
        return
    ok = bool(recon["matches"].all())
    ui.banner("pass" if ok else "error", "Reconciled." if ok else "Mismatch.",
              f"{len(recon)} totals compared between the file as read and the PostgreSQL table "
              + ("; all equal." if ok else "; see the rows marked No."))
    view = recon.copy()
    view["matches"] = view["matches"].map({True: "Yes", False: "No"})
    st.dataframe(view, hide_index=True, width="stretch", column_config={
        "item": st.column_config.TextColumn("Total", width="large"),
        "source": st.column_config.NumberColumn("Source file", format="localized"),
        "database": st.column_config.NumberColumn("PostgreSQL", format="localized"),
        "matches": st.column_config.TextColumn("Equal", width="small"),
    })


def _guide() -> None:
    st.markdown(
        """
**What this page answers.** Before any model is trained, can the source data be trusted, and what was decided
about every irregularity?

**Severities.** *Error* blocks the load: nothing reaches the database. *Warning* needs a recorded decision but does
not block. *Info* records an expected property, such as negative bill amounts. *Pass* means the check ran and found
nothing.

**Undocumented codes.** The official description defines repayment status as −1 (paid duly) and 1–9 (months of
delay). The file also contains −2 and 0, and education and marital status contain codes the description does not
define. These are kept exactly as delivered and flagged, never merged silently into a documented code. How each is
treated in the models is decided in Phase 2 from Train-only evidence and recorded here.

**Why rows are never dropped silently.** Every excluded or changed value must have a count and a reason, so the
effect of each decision can be audited.

**Label-free.** All statistics on this page ignore the default flag, so using every row does not leak
information into model design. The full-file default rate is reported once for planning only.
"""
    )
