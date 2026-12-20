"""Reusable interface pieces. Every page is assembled from these so the product looks
and behaves the same everywhere. Any text that may come from data is escaped before
it is placed in HTML; only these helpers build markup."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from html import escape

import pandas as pd
import streamlit as st

from cri.ui import theme
from cri.ui.registry import CURRENT_PHASE, STAGES, Module

__all__ = ["escape", "badge", "context_bar", "page_header", "banner", "section", "Kpi", "kpi_strip", "Col",
           "table", "empty_state", "error_state", "key_values", "bullet_list", "fmt_int", "fmt_pct",
           "fmt_money", "fmt_ci"]


# --------------------------------------------------------------------------------
# formatting

def _missing(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or value is pd.NA


def fmt_int(value) -> str:
    return "—" if _missing(value) else f"{int(value):,}"


def fmt_pct(value, digits: int = 1) -> str:
    return "—" if _missing(value) else f"{100 * float(value):.{digits}f}%"


def fmt_money(value, currency: str = "NT$") -> str:
    if _missing(value):
        return "—"
    v = float(value)
    for div, suffix in ((1e9, "bn"), (1e6, "m"), (1e3, "k")):
        if abs(v) >= div:
            return f"{currency}{v / div:,.{1 if div > 1e3 else 0}f}{suffix}"
    return f"{currency}{v:,.0f}"


def fmt_ci(low, high, digits: int = 1) -> str:
    if _missing(low) or _missing(high):
        return "—"
    return f"{100 * low:.{digits}f}–{100 * high:.{digits}f}%"


# --------------------------------------------------------------------------------
# small pieces

def badge(severity: str, text: str | None = None) -> str:
    style = theme.STATUS.get(severity, theme.STATUS["neutral"])
    label = escape(text if text is not None else style["label"])
    return (f'<span class="cri-badge" style="color:{style["fg"]};background:{style["bg"]};'
            f'border-color:{style["border"]}">{label}</span>')


def context_bar(crumbs: Sequence[str], chips: Sequence[tuple[str, str, str | None]]) -> None:
    """Thin product bar above every page: where you are, and what data the page shows.
    chips are (label, value, dot colour or None)."""
    crumb_html = '<span>/</span>'.join(
        f"<b>{escape(c)}</b>" if i == len(crumbs) - 1 else escape(c) for i, c in enumerate(crumbs))
    chip_html = "".join(
        f'<span class="cri-chip">'
        + (f'<span class="dot" style="background:{dot}"></span>' if dot else "")
        + f"<i>{escape(label)}</i><b>{escape(value)}</b></span>"
        for label, value, dot in chips)
    st.html(f'<div class="cri-bar"><div class="cri-crumb">{crumb_html}</div>'
            f'<div class="cri-chips">{chip_html}</div></div>')


def page_header(module: Module | None, title: str, question: str) -> None:
    st.html(f'<div class="cri-head"><h1>{escape(title)}</h1><p>{escape(question)}</p></div>')


_BANNER_ICON = {"pass": "✓", "info": "i", "warning": "!", "error": "×", "neutral": "·"}


def banner(severity: str, title: str, body: str) -> None:
    style = theme.STATUS.get(severity, theme.STATUS["neutral"])
    st.html(
        f'<div class="cri-banner" role="status" style="color:{style["fg"]};background:{style["bg"]};'
        f'border-color:{style["border"]}"><span class="ic">{_BANNER_ICON.get(severity, "·")}</span>'
        f'<div><b>{escape(title)}</b> {escape(body)}</div></div>'
    )


def section(title: str, caption: str | None = None, aside: str | None = None) -> None:
    html = (f'<div class="cri-section"><h3>{escape(title)}</h3>'
            + (f'<span class="aside">{escape(aside)}</span>' if aside else "") + "</div>")
    if caption:
        html += f'<p class="cri-caption">{escape(caption)}</p>'
    st.html(html)


@dataclass(frozen=True)
class Kpi:
    label: str
    value: str
    sub: str = ""
    swatch: str | None = None   # optional colour chip that ties the figure to a chart series or a risk state


def kpi_strip(items: Sequence[Kpi]) -> None:
    cells = "".join(
        f'<div class="cri-kpi" role="group" aria-label="{escape(k.label)}"><div class="l">{escape(k.label)}</div>'
        f'<div class="v">'
        + (f'<span class="accent" style="background:{k.swatch}"></span>' if k.swatch else "")
        + f'{escape(k.value)}</div><div class="s">{escape(k.sub) or "&nbsp;"}</div></div>'
        for k in items)
    st.html(f'<div class="cri-kpis" style="--n:{len(items)}">{cells}</div>')


def key_values(items: dict[str, str]) -> None:
    rows = "".join(f"<span>{escape(k)}</span><b>{escape(str(v))}</b>" for k, v in items.items())
    st.html(f'<div class="cri-kv">{rows}</div>')


def bullet_list(items: Sequence[str]) -> None:
    st.html('<ul class="cri-list">' + "".join(f"<li>{escape(x)}</li>" for x in items) + "</ul>")


# --------------------------------------------------------------------------------
# analytical table

@dataclass(frozen=True)
class Col:
    """One table column.

    kind: text | strong | muted | mono | wrap | nowrap | strong_nowrap | muted_nowrap | int | pct | money | badge | share | interval | html
    * badge:   value is (severity, text)
    * share:   a proportion drawn as a small bar plus its percentage
    * interval: needs `low`, `high` (column names) and draws the estimate with its 95% interval on a
      common scale, with an optional dashed reference line (`ref`)
    * html:    value is trusted markup built by this module's helpers (never raw data)
    """
    key: str
    label: str
    kind: str = "text"
    low: str | None = None
    high: str | None = None
    ref: float | None = None
    color: Callable[[pd.Series], str] | None = None


_NUMERIC = {"int", "pct", "money", "share"}


def _cell(col: Col, row: pd.Series, scale: tuple[float, float] | None) -> str:
    value = row.get(col.key)
    if col.kind == "int":
        return f'<td class="num">{fmt_int(value)}</td>'
    if col.kind == "pct":
        return f'<td class="num">{fmt_pct(value)}</td>'
    if col.kind == "money":
        return f'<td class="num">{fmt_money(value)}</td>'
    if col.kind == "badge":
        sev, text = value if isinstance(value, tuple) else ("neutral", str(value))
        return f"<td>{badge(sev, text)}</td>"
    if col.kind == "html":
        return f"<td>{value}</td>"
    if col.kind == "share":
        width = 0 if _missing(value) else max(1.0, 60 * float(value))
        return (f'<td class="num"><div class="cri-share"><span>{fmt_pct(value)}</span>'
                f'<span class="b" style="width:{width:.1f}px"></span></div></td>')
    if col.kind == "interval":
        lo_v, hi_v = row.get(col.low), row.get(col.high)
        if _missing(value) or _missing(lo_v) or _missing(hi_v) or scale is None:
            return "<td></td>"
        s0, s1 = scale

        def pos(x: float) -> float:
            return 100 * (float(x) - s0) / (s1 - s0) if s1 > s0 else 0.0
        colour = col.color(row) if col.color else theme.ACCENT
        ref = (f'<span class="ref" style="left:{pos(col.ref):.2f}%"></span>' if col.ref is not None else "")
        return (f'<td><div class="cri-bar-cell" title="{fmt_pct(value)} ({fmt_ci(lo_v, hi_v)})">'
                f'<span class="track"></span>{ref}'
                f'<span class="ci" style="left:{pos(lo_v):.2f}%;width:{max(pos(hi_v) - pos(lo_v), 0.6):.2f}%">'
                f'</span><span class="pt" style="left:{pos(value):.2f}%;background:{colour}"></span>'
                f"</div></td>")
    text = "—" if _missing(value) else escape(str(value))
    cls = {"strong": "strong", "muted": "muted", "mono": "mono", "wrap": "wrap", "nowrap": "nowrap",
           "strong_nowrap": "strong nowrap", "muted_nowrap": "muted nowrap"}.get(col.kind, "")
    return f'<td class="{cls}">{text}</td>' if cls else f"<td>{text}</td>"


def table(frame: pd.DataFrame, columns: Sequence[Col], *, max_height: int | None = None,
          caption: str | None = None) -> None:
    if frame.empty:
        st.html('<p class="cri-caption">No rows.</p>')
        return
    scale = None
    for col in columns:
        if col.kind == "interval":
            lo = float(frame[col.low].min())
            hi = float(frame[col.high].max())
            if col.ref is not None:
                lo, hi = min(lo, col.ref), max(hi, col.ref)
            pad = 0.04 * (hi - lo or 1)
            scale = (max(0.0, lo - pad), min(1.0, hi + pad))
    head = "".join(
        f'<th class="{"num" if c.kind in _NUMERIC else ""}">{escape(c.label)}</th>' for c in columns)
    body = "".join("<tr>" + "".join(_cell(c, row, scale) for c in columns) + "</tr>"
                   for _, row in frame.iterrows())
    style = f' style="max-height:{max_height}px"' if max_height else ""
    cap = f'<p class="cri-caption">{escape(caption)}</p>' if caption else ""
    st.html(f'<div class="cri-table-wrap"{style}><table class="cri-table"><thead><tr>{head}</tr></thead>'
            f"<tbody>{body}</tbody></table></div>{cap}")


# --------------------------------------------------------------------------------
# states

def empty_state(what: str, stage_keys: tuple[str, ...] | list[str], *, note: str | None = None) -> None:
    """Honest not-available panel: what is missing, which stage makes it, how, and when."""
    stages = [STAGES[k] for k in stage_keys]
    produced = "; ".join(f"{s.label} (Phase {s.phase})" for s in stages)
    commands = " then ".join(f"<code>{escape(s.command)}</code>" for s in stages)
    built_now = all(s.phase <= CURRENT_PHASE for s in stages)
    run_line = (f"<p><b>Run:</b> {commands}</p>" if built_now
                else f"<p><b>Command once built:</b> {commands}</p>")
    extra = f"<p>{escape(note)}</p>" if note else ""
    st.html(
        f'<div class="cri-empty" role="note"><div class="ic">∅</div><div class="body">'
        f"<h4>Not available yet: {escape(what)}</h4>"
        f"<p><b>Produced by:</b> {escape(produced)}</p>{run_line}{extra}"
        f"<p>No placeholder or example numbers are shown in its place.</p></div></div>"
    )


def error_state(what: str, exc: Exception) -> None:
    st.error(
        f"**{what} could not be displayed.** {exc}\n\n"
        "The full error is in `logs/cri.log`. Re-running the stage that produces this output usually fixes a "
        "damaged file.",
        icon=":material/error:",
    )
