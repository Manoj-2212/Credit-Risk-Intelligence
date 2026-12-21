"""Page scaffolding shared by every page: the context bar, the page header and the data
notices, so every page opens the same way in both modes."""

from __future__ import annotations

import streamlit as st

from cri.ui import components as ui
from cri.ui.data import Context, context_or_stop
from cri.ui.registry import Page, page
from cri.ui.theme import STATUS, apply_base_style


def data_source_chip(ctx: Context) -> tuple[str, str, str | None]:
    ingest = ctx.stage("ingest")
    if not ingest:
        return ("Data", "Not loaded", STATUS["neutral"]["fg"])
    if ingest.get("status") == "failed":
        return ("Data", "Last load failed", STATUS["error"]["fg"])
    kind = ingest.get("source_kind")
    if kind == "synthetic":
        return ("Data", "Synthetic", STATUS["warning"]["fg"])
    if kind == "uploaded":
        return ("Data", "Uploaded file", STATUS["pass"]["fg"])
    return ("Data", "Verified source file", STATUS["pass"]["fg"])


def model_chip(ctx: Context) -> tuple[str, str, str | None]:
    if ctx.stage_ready("evaluation"):
        return ("Models", "Trained and tested", STATUS["pass"]["fg"])
    if ctx.stage_ready("models"):
        return ("Models", "Trained, not yet tested", STATUS["info"]["fg"])
    return ("Models", "Not trained", STATUS["neutral"]["fg"])


def context_chips(ctx: Context) -> list[tuple[str, str, str | None]]:
    chips = [("Dataset", ctx.ds.name, None), data_source_chip(ctx), model_chip(ctx)]
    if ctx.analyst:
        split = ctx.stage("split")
        if split and split.get("sha256"):
            chips.insert(2, ("Split", str(split["sha256"])[:8], None))
    return chips


def open_page(crumbs: list[str], title: str, question: str, ctx: Context) -> None:
    ui.context_bar(crumbs, context_chips(ctx))
    mode = '<span class="cri-mode">Analyst mode</span>' if ctx.analyst else ""
    st.html(f'<div class="cri-head"><h1>{ui.escape(title)}{mode}</h1><p>{ui.escape(question)}</p></div>')
    data_notice(ctx)


def start_page(slug: str) -> tuple[Context, Page]:
    apply_base_style()
    ctx = context_or_stop()
    pg = page(slug)
    open_page([pg.section(ctx.analyst), pg.title(ctx.analyst)], pg.title(ctx.analyst), pg.ask(ctx.analyst), ctx)
    return ctx, pg


def data_notice(ctx: Context) -> None:
    ingest = ctx.stage("ingest")
    if not ingest:
        return
    if ingest.get("source_kind") == "synthetic":
        ui.banner("warning", "Synthetic data.",
                  "These values were generated for development and testing. They describe no real customers; "
                  "no figure on this page is a finding.")
    if ingest.get("status") == "failed":
        ui.banner("error", "The last data load failed.",
                  "Nothing from that run was loaded. Data Health lists the blocking problems.")


def needs(ctx: Context, what: str, stages: tuple[str, ...] | list[str], note: str | None = None) -> bool:
    """Show the not-available state when a needed stage has not run. True means stop."""
    missing = [k for k in stages if not ctx.stage_ready(k)]
    if not missing:
        return False
    ui.empty_state(what, missing, note=note, uploaded=ctx.ds.kind == "uploaded")
    return True


def stop_if(ctx: Context, what: str, stages) -> None:
    if needs(ctx, what, stages):
        st.stop()


def entity(ctx: Context, plural: bool = True) -> str:
    return ctx.ds.entity_plural if plural else ctx.ds.entity_label


MODEL_NAMES = {"logistic": ("Statistical model", "Logistic Regression"),
               "scorecard": ("Points scorecard", "WoE scorecard"),
               "lightgbm": ("Machine-learning model", "LightGBM")}


def model_name(ctx: Context, m: str) -> str:
    business, analyst = MODEL_NAMES[m]
    return analyst if ctx.analyst else f"{business} ({analyst})"


def show_bin(ctx: Context, feature: str, label) -> str:
    """A bin label people can read: bare numbers get context and empty values get their meaning."""
    text = str(label)
    from cri.analysis import level_names
    text = level_names(ctx.ds).get(text, text)
    if text == "Not recorded":
        return ctx.ds.meta.get("missing_labels", {}).get(feature, "Not recorded")
    try:
        float(text.replace(",", ""))
        return f"Value {text}"
    except ValueError:
        return text


def compare_word(rate: float, low: float, high: float, avg: float) -> str:
    if low > avg:
        return "Higher than average"
    if high < avg:
        return "Lower than average"
    return "Not clearly different"


def pct_points(v: float) -> str:
    return f"{v * 100:+.1f} points"
