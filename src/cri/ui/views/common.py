"""Page scaffolding shared by every module: the context bar, the page header and the
data notices, so every page opens the same way."""

from __future__ import annotations

import streamlit as st

from cri.ui import components as ui
from cri.ui.data import Context, context_or_stop
from cri.ui.registry import STAGES, Module, module
from cri.ui.theme import STATUS, apply_base_style


def data_source_chip(ctx: Context) -> tuple[str, str, str | None]:
    ingest = ctx.stage("ingest")
    if not ingest:
        return ("Data", "Not loaded", STATUS["neutral"]["fg"])
    if ingest.get("status") == "failed":
        return ("Data", "Last load failed", STATUS["error"]["fg"])
    if ingest.get("source_kind") == "synthetic":
        return ("Data", "Synthetic", STATUS["warning"]["fg"])
    return ("Data", "UCI source file", STATUS["pass"]["fg"])


def model_chip(ctx: Context) -> tuple[str, str, str | None]:
    if ctx.stage_ready("evaluation"):
        return ("Models", "Evaluated", STATUS["pass"]["fg"])
    if ctx.stage_ready("models"):
        return ("Models", "Trained, not evaluated", STATUS["info"]["fg"])
    return ("Models", "Not trained", STATUS["neutral"]["fg"])


def context_chips(ctx: Context) -> list[tuple[str, str, str | None]]:
    chips = [("Dataset", ctx.spec.name, None), data_source_chip(ctx)]
    split = ctx.stage("split")
    if split and split.get("sha256"):
        chips.append(("Split", str(split["sha256"])[:8], None))
    chips.append(model_chip(ctx))
    return chips


def open_page(crumbs: list[str], title: str, question: str, ctx: Context, mod: Module | None = None) -> None:
    ui.context_bar(crumbs, context_chips(ctx))
    ui.page_header(mod, title, question)
    data_notice(ctx)


def start_page(slug: str) -> tuple[Context, Module]:
    apply_base_style()
    ctx = context_or_stop()
    mod = module(slug)
    open_page([mod.section, mod.title], mod.title, mod.question, ctx, mod)
    return ctx, mod


def data_notice(ctx: Context) -> None:
    ingest = ctx.stage("ingest")
    if not ingest:
        return
    if ingest.get("source_kind") == "synthetic":
        ui.banner("warning", "Synthetic data.",
                  "These values were generated for development and testing. They are not the UCI dataset and "
                  "describe no real cardholders; no figure on this page is a finding.")
    if ingest.get("status") == "failed":
        ui.banner("error", "The last ingestion failed.",
                  "Nothing from that run was loaded into the database. The Data Quality page lists the blocking "
                  "findings.")


def missing_module(ctx: Context, mod: Module) -> bool:
    """Show the module's not-available state when any stage it needs has not run.
    Returns True when the page should stop."""
    missing = [k for k in mod.stages if not ctx.stage_ready(k)]
    if not missing:
        return False
    names = ", ".join(STAGES[k].label.lower() for k in missing)
    ui.empty_state(f"{mod.title} needs output from: {names}", missing,
                   note=f"This module is scheduled for Phase {mod.phase}.")
    return True


def stop_if_missing(ctx: Context, mod: Module) -> None:
    if missing_module(ctx, mod):
        st.stop()
