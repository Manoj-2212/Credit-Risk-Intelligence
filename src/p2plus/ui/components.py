"""Reusable interface pieces. Every page is assembled from these so the product looks
and behaves the same everywhere. Any text that may come from data is escaped."""

from __future__ import annotations

from html import escape

import streamlit as st

from p2plus.ui import theme
from p2plus.ui.registry import STAGES, Module


def badge(severity: str, text: str | None = None) -> str:
    style = theme.STATUS.get(severity, theme.STATUS["neutral"])
    label = escape(text if text is not None else style["label"])
    return (f'<span class="p2-badge" style="color:{style["fg"]};background:{style["bg"]};'
            f'border-color:{style["border"]}">{label}</span>')


def page_header(module: Module | None, title: str, question: str, meta: dict[str, str] | None = None) -> None:
    eyebrow = f"Module {module.number} · {module.section}" if module else "P2+ Credit Risk Intelligence"
    meta_html = ""
    if meta:
        items = "".join(f"<span>{escape(k)} <b>{escape(str(v))}</b></span>" for k, v in meta.items())
        meta_html = f'<div class="p2-meta">{items}</div>'
    st.html(
        f'<div class="p2-header"><div class="p2-eyebrow">{escape(eyebrow)}</div>'
        f'<p class="p2-title">{escape(title)}</p><p class="p2-question">{escape(question)}</p>{meta_html}</div>'
    )


def banner(severity: str, title: str, body: str) -> None:
    style = theme.STATUS.get(severity, theme.STATUS["neutral"])
    st.html(
        f'<div class="p2-banner" role="status" style="color:{style["fg"]};background:{style["bg"]};'
        f'border-color:{style["border"]};border-left-color:{style["fg"]}"><b>{escape(title)}</b> {escape(body)}</div>'
    )


def section(title: str, caption: str | None = None) -> None:
    html = f'<div class="p2-section">{escape(title)}</div>'
    if caption:
        html += f'<p class="p2-caption">{escape(caption)}</p>'
    st.html(html)


def empty_state(what: str, stage_keys: tuple[str, ...] | list[str], *, note: str | None = None) -> None:
    """Honest not-available panel: what is missing, which stage makes it, how, and when."""
    stages = [STAGES[k] for k in stage_keys]
    produced = "; ".join(f"{s.label} (Phase {s.phase})" for s in stages)
    commands = " then ".join(f"<code>{escape(s.command)}</code>" for s in stages)
    built_now = all(s.phase <= 1 for s in stages)
    run_line = (f"<p><b>Run:</b> {commands}</p>" if built_now
                else f"<p><b>Command once built:</b> {commands}</p>")
    extra = f"<p>{escape(note)}</p>" if note else ""
    st.html(
        f'<div class="p2-empty" role="note"><h4>Not available yet: {escape(what)}</h4>'
        f"<p><b>Produced by:</b> {escape(produced)}</p>{run_line}{extra}"
        f"<p>No placeholder or example numbers are shown in its place.</p></div>"
    )


def error_state(what: str, exc: Exception) -> None:
    st.error(
        f"**{what} could not be displayed.** {exc}\n\n"
        "The full error is in `logs/p2plus.log`. Re-running the stage that produces this output usually fixes a "
        "damaged file.",
        icon=":material/error:",
    )


def key_values(items: dict[str, str]) -> None:
    rows = "".join(f"<div>{escape(k)}: <b>{escape(str(v))}</b></div>" for k, v in items.items())
    st.html(f'<div class="p2-kv">{rows}</div>')


def fmt_int(value) -> str:
    return "—" if value is None else f"{int(value):,}"


def fmt_pct(value, digits: int = 1) -> str:
    return "—" if value is None else f"{100 * float(value):.{digits}f}%"
