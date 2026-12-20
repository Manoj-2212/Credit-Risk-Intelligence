"""Page scaffolding shared by every module."""

from __future__ import annotations

import streamlit as st

from p2plus.ui import components as ui
from p2plus.ui.data import Context, context_or_stop
from p2plus.ui.registry import STAGES, Module, module
from p2plus.ui.theme import apply_base_style


def start_page(slug: str) -> tuple[Context, Module]:
    apply_base_style()
    ctx = context_or_stop()
    mod = module(slug)
    meta = {"Dataset": ctx.spec.name}
    ingest = ctx.stage("ingest")
    if ingest:
        meta["Data"] = "Synthetic (development)" if ingest.get("source_kind") == "synthetic" else "UCI source file"
        meta["Loaded"] = ingest.get("updated_at", "")[:16].replace("T", " ") + " UTC"
    ui.page_header(mod, mod.title, mod.question, meta)
    data_notice(ctx)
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
