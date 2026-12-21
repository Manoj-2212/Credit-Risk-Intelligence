"""Customer Groups (Business) / Segment Analysis (Analyst).

Which groups of customers default more often, and how sure can we be? Rates come from the
analysis sample (Train partition) only, with Wilson 95% ranges. Comparisons are
descriptive: a group's higher rate is an association, not a cause.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact
from cri.ui.views.common import compare_word, entity, needs, show_bin, start_page


def render() -> None:
    ctx, _ = start_page("customer_groups")
    if needs(ctx, "customer groups", ["eda"]):
        return
    segs = read_artefact(ctx, "eda/segment_rates.parquet")
    kpis = read_artefact(ctx, "eda/portfolio_kpis.parquet")
    if segs is None or segs.empty or kpis is None:
        ui.unavailable("Customer groups", "The analysis ran but produced no groups for this dataset.")
        return
    avg = float(kpis.iloc[0]["default_rate"])
    segs = segs.copy()
    segs["level_shown"] = [show_bin(ctx, s, lv) for s, lv in zip(segs["segment"], segs["level"])]
    segs["comparison"] = [compare_word(r, lo, hi, avg)
                          for r, lo, hi in zip(segs["default_rate"], segs["ci_low"], segs["ci_high"])]

    _overview(ctx, segs, avg)
    _one_grouping(ctx, segs, avg)
    _all_groups(ctx, segs, avg)


def _overview(ctx: Context, segs: pd.DataFrame, avg: float) -> None:
    ent = entity(ctx)
    solid = segs[~segs["small_sample"]]
    items = []
    spread = (solid.groupby("segment_title")["default_rate"].agg(lambda s: s.max() - s.min())
              .sort_values(ascending=False))
    if not spread.empty:
        name = spread.index[0]
        g = solid[solid["segment_title"] == name].sort_values("default_rate")
        items.append(("info", f"{name} separates {ent} most clearly.",
                      f"Its groups range from {ui.fmt_pct(g['default_rate'].iloc[0])} "
                      f"(“{g['level_shown'].iloc[0]}”) to {ui.fmt_pct(g['default_rate'].iloc[-1])} "
                      f"(“{g['level_shown'].iloc[-1]}”)."))
    higher = solid[solid["comparison"] == "Higher than average"]
    lower = solid[solid["comparison"] == "Lower than average"]
    if not higher.empty:
        share = higher.groupby("segment")["share_of_accounts"].sum().max()
        items.append(("risk", f"{len(higher)} groups default clearly more often than the {ui.fmt_pct(avg)} average.",
                      "“Clearly” means the whole 95% range sits above the average, so chance alone is an "
                      f"unlikely explanation. The largest such grouping covers {ui.fmt_pct(share)} of {ent}."))
    if not lower.empty:
        items.append(("good", f"{len(lower)} groups default clearly less often than average.", ""))
    small = int(segs["small_sample"].sum())
    if small:
        items.append(("neutral", f"{small} groups are small samples.",
                      "They are drawn hollow; their ranges are wide and their rates can move a lot with more data."))
    ui.findings(items, title="What the groups show")


def _one_grouping(ctx: Context, segs: pd.DataFrame, avg: float) -> None:
    ent = entity(ctx)
    groupings = (segs[["segment", "segment_title", "segment_description"]].drop_duplicates("segment")
                 .reset_index(drop=True))
    ui.section(ctx.t("Compare groups", "Default rate by segment level"),
               ctx.t(f"Pick a way of grouping {ent}. Each row shows the group's default rate (the mark) and the "
                     "range the true rate very likely lies in (the line).",
                     "Wilson 95% intervals; colour and shape show whether the interval excludes the Train average."))
    c1, c2 = st.columns([2, 3], gap="large")
    with c1:
        label = st.selectbox(ctx.t(f"Group {ent} by", "Segment"), groupings["segment_title"].tolist(),
                             key="grp_segment")
    row = groupings[groupings["segment_title"] == label].iloc[0]
    with c2:
        st.html(f'<p class="cri-caption" style="margin-top:1.9rem">{ui.escape(row["segment_description"])}</p>')
    data = segs[segs["segment"] == row["segment"]].sort_values("level_order")
    data = data.assign(level=data["level_shown"])
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.html(charts.risk_legend_html())
        theme.chart(charts.dot_whisker(data, avg), key=f"grp_chart_{row['segment']}")
    with right:
        st.html(f'<div class="cri-findings"><div class="t">Reading this grouping</div><ul>'
                + "".join(f"<li><span class='mk'>●</span><div>{ui.escape(s)}</div></li>"
                          for s in _interpret(ctx, data, avg)) + "</ul></div>")
    cols = [ui.Col("level", "Group", "strong"), ui.Col("accounts", "Customers", "int"),
            ui.Col("share_of_accounts", "Share", "share"),
            ui.Col("default_rate", "Default rate", "interval", low="ci_low", high="ci_high", ref=avg,
                   color=lambda r: theme.RISK[{"Higher than average": "higher", "Lower than average": "lower"}
                                              .get(r["comparison"], "similar")]["color"]),
            ui.Col("rate_txt", "Rate and 95% range", "nowrap"), ui.Col("comparison", "Compared with average", "muted")]
    data = data.assign(rate_txt=[f"{ui.fmt_pct(r)} ({ui.fmt_ci(lo, hi)})"
                                 for r, lo, hi in zip(data["default_rate"], data["ci_low"], data["ci_high"])])
    if ctx.analyst:
        cols.insert(2, ui.Col("defaults", "Defaults", "int"))
    ui.table(data, cols)


def _interpret(ctx: Context, data: pd.DataFrame, avg: float) -> list[str]:
    ent = entity(ctx)
    solid = data[~data["small_sample"]]
    if solid.empty:
        return ["Every group here is a small sample, so no reliable comparison can be made."]
    hi = solid.sort_values("default_rate").iloc[-1]
    lo = solid.sort_values("default_rate").iloc[0]
    out = [f"Highest: “{hi['level']}” at {ui.fmt_pct(hi['default_rate'])}, about "
           f"{hi['default_rate'] / avg:.1f} times the {ui.fmt_pct(avg)} average." if avg else "",
           f"Lowest: “{lo['level']}” at {ui.fmt_pct(lo['default_rate'])}."]
    if lo["default_rate"] > 0:
        out.append(f"{ent.capitalize()} in the highest group defaulted {hi['default_rate'] / lo['default_rate']:.1f} "
                   "times as often as those in the lowest.")
    overlap = hi["ci_low"] <= lo["ci_high"]
    out.append("Their 95% ranges overlap, so the difference may be chance." if overlap else
               "Their 95% ranges do not overlap, so the difference is very unlikely to be chance.")
    out.append("This shows where defaults concentrate, not why. Groups often differ in other ways too "
               "(for example, repayment history), which may explain the gap.")
    return [s for s in out if s]


def _all_groups(ctx: Context, segs: pd.DataFrame, avg: float) -> None:
    ent = entity(ctx)
    ui.section(ctx.t("Search all groups", "All segment levels"),
               f"Every group from every grouping. Sort by clicking a column header; filter to find groups that "
               f"need attention.")
    c1, c2, c3 = st.columns([2, 2, 1.4], gap="medium")
    with c1:
        query = st.text_input("Search", placeholder="e.g. late, university, 30k", key="grp_search")
    with c2:
        which = st.multiselect("Compared with average", ["Higher than average", "Not clearly different",
                                                         "Lower than average"], key="grp_cmp",
                               placeholder="All groups")
    with c3:
        min_share = st.number_input(f"Smallest group (% of {ent})", 0.0, 50.0, 0.0, 0.5, key="grp_min")
    view = segs.copy()
    if query:
        q = query.lower()
        view = view[view["segment_title"].str.lower().str.contains(q, regex=False)
                    | view["level_shown"].str.lower().str.contains(q, regex=False)]
    if which:
        view = view[view["comparison"].isin(which)]
    view = view[view["share_of_accounts"] * 100 >= min_share]
    out = pd.DataFrame({
        "Grouping": view["segment_title"], "Group": view["level_shown"], "Customers": view["accounts"],
        "Share %": view["share_of_accounts"] * 100, "Default rate %": view["default_rate"] * 100,
        "Range from %": view["ci_low"] * 100, "Range to %": view["ci_high"] * 100,
        "vs average": view["comparison"], "Small sample": view["small_sample"]})
    if ctx.analyst:
        out.insert(3, "Defaults", view["defaults"])
    pct = st.column_config.NumberColumn(format="%.1f%%")
    st.dataframe(out.sort_values("Default rate %", ascending=False), hide_index=True, width="stretch",
                 height=min(420, 38 + 35 * max(len(out), 1)),
                 column_config={"Share %": pct, "Range from %": pct, "Range to %": pct,
                                "Default rate %": st.column_config.ProgressColumn(
                                    "Default rate", format="%.1f%%", min_value=0, max_value=100),
                                "Customers": st.column_config.NumberColumn(format="localized"),
                                "Small sample": st.column_config.CheckboxColumn(
                                    help="Fewer than the minimum customers or defaults: read with care")})
    ui.note(f"{len(out):,} of {len(segs):,} groups shown. Rates use the analysis sample only "
            f"(the {ent} held back to test the models are not included).")
