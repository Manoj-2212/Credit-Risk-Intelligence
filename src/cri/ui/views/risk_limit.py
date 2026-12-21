"""Lending Risk Limit (Business) / Cutoff Simulator (Analyst).

What happens to reviews, missed defaults and cost if the risk limit moves? The trade-off
curve is measured on the Threshold-validation partition (customers the models were not
trained on). Portfolio impact uses every account's frozen prediction (no outcomes needed).
The frozen limit's Test result is shown separately and never changes with the slider.
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import read_artefact, read_json
from cri.ui.views.common import entity, model_name, needs, start_page


def render() -> None:
    ctx, _ = start_page("risk_limit")
    if needs(ctx, "the risk-limit simulator", ["models"]):
        return
    curve_all = read_artefact(ctx, "models/threshold_curve.parquet")
    frozen = read_json(ctx, "models/frozen.json") or {}
    parts = read_artefact(ctx, "split/partition_summary.parquet")
    if curve_all is None or parts is None:
        ui.unavailable("The risk-limit simulator", "The threshold check was not saved by the model run.")
        return
    ent = entity(ctx)
    cfg = frozen.get("settings", {})
    frozen_limit = float(frozen.get("risk_limit", 0.5))
    primary = frozen.get("primary_model", "lightgbm")
    n_thr = int(parts.loc[parts["partition"] == "threshold", "rows"].iloc[0])

    st.html('<p class="cri-caption">The risk limit is the predicted chance of default above which a customer is '
            'flagged for review. A lower limit catches more future defaults but also flags more good customers. '
            'The best limit depends on what a missed default costs compared with what a good customer earns. '
            'This page simulates; it does not change the frozen models.</p>')
    c1, c2, c3, c4 = st.columns([1.3, 1.3, 2.6, 1.6], gap="medium")
    with c1:
        loss = st.number_input("Loss from one missed default", 0.5, 100.0, float(cfg.get("loss", 5.0)), 0.5,
                               key="rl_loss", help="In units of the margin on one good customer. "
                                                   "5 means a default loses five times what a good customer earns.")
    with c2:
        margin = st.number_input("Margin from one good customer", 0.1, 20.0, float(cfg.get("margin", 1.0)), 0.1,
                                 key="rl_margin")
    breakeven = margin / (margin + loss)
    with c3:
        options = sorted(curve_all["limit"].round(4).unique().tolist())
        default = min(options, key=lambda v: abs(v - frozen_limit))
        limit = st.select_slider("Risk limit (predicted chance of default)", options, value=default,
                                 format_func=_lim, key="rl_limit")
    with c4:
        model = primary
        if ctx.analyst:
            model = st.selectbox("Model", sorted(curve_all["model"].unique()),
                                 index=sorted(curve_all["model"].unique()).index(primary), key="rl_model",
                                 format_func=lambda k: model_name(ctx, k))
    curve = curve_all[curve_all["model"] == model].copy()
    curve["cost"] = 1000 * (curve["missed_defaults"] * loss + curve["good_flagged"] * margin) / n_thr
    best = curve.loc[curve["cost"].idxmin()]
    at = curve.iloc[(curve["limit"] - limit).abs().argsort()].iloc[0]

    ui.kpi_strip([
        ui.Kpi("Break-even limit", ui.fmt_pct(breakeven), "margin ÷ (margin + loss)",
               explain=None),
        ui.Kpi("Lowest-cost limit (check data)", ui.fmt_pct(best["limit"], 0), f"Cost {best['cost']:,.0f} per 1,000"),
        ui.Kpi("Your limit", _lim(limit), f"Cost {at['cost']:,.0f} per 1,000",
               swatch=theme.RISK["higher"]["color"]),
        ui.Kpi("Defaults caught", ui.fmt_pct(at["defaults_caught_share"]),
               f"{ui.fmt_pct(at['flagged_share'])} of {ent} flagged"),
    ])
    ui.findings(_reading(ctx, at, best, breakeven, limit, frozen_limit), title="Reading this limit")

    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.section(ctx.t("Cost of each possible limit", "Expected cost per 1,000 (Threshold-validation)"),
                   "Measured on customers set aside only for this check. The red line is your limit; the dashed "
                   "line is the lowest-cost limit.")
        theme.chart(_cost_chart(curve, limit, float(best["limit"])), key="rl_cost")
    with right:
        ui.section("What the limit trades off", "Moving the limit right flags fewer customers and catches fewer "
                                                "defaults.")
        theme.chart(_tradeoff_chart(curve, limit), key="rl_trade")
    _impact(ctx, limit)
    _frozen(ctx, frozen_limit, primary, loss, margin)


def _lim(v: float) -> str:
    """Whole percentages print without decimals; the frozen limit (1/6) keeps one."""
    return f"{v:.0%}" if round(v, 2) == round(v, 4) else f"{v:.1%}"


def _reading(ctx, at, best, breakeven, limit, frozen_limit) -> list[tuple[str, str, str]]:
    ent = entity(ctx)
    out = [("info", f"At {_lim(limit)}, {at['flagged_share']:.0%} of {ent} would be flagged for review and "
                    f"{at['defaults_caught_share']:.0%} of the defaults would be among them.",
            f"Among {ent} not flagged, {ui.fmt_pct(at['default_rate_not_flagged'])} still defaulted.")]
    gap = at["cost"] - best["cost"]
    if gap > 0.5:
        out.append(("watch", f"This costs {gap:,.0f} more per 1,000 {ent} than the lowest-cost limit "
                             f"({best['limit']:.0%}).", "Under the cost assumptions above."))
    else:
        out.append(("good", "This limit is at or near the lowest cost under these assumptions.", ""))
    if abs(best["limit"] - breakeven) > 0.05:
        out.append(("watch", f"The lowest-cost limit ({best['limit']:.0%}) is some way from the break-even "
                             f"{breakeven:.0%}.",
                    "Break-even assumes the predicted chances are exactly right; a gap suggests they are slightly "
                    "off in this range or the check sample is noisy."))
    if abs(limit - frozen_limit) > 0.005:
        out.append(("neutral", f"The frozen models use {frozen_limit:.0%}.",
                    "Changing it here is a simulation; the held-back test result below stays at the frozen limit."))
    return out


def _cost_chart(curve: pd.DataFrame, limit: float, best: float) -> alt.LayerChart:
    line = alt.Chart(curve).mark_line(strokeWidth=2, color=theme.SERIES[0]).encode(
        x=alt.X("limit:Q", title="Risk limit", axis=alt.Axis(format=".0%")),
        y=alt.Y("cost:Q", title="Expected cost per 1,000", axis=alt.Axis(grid=True)),
        tooltip=[alt.Tooltip("limit:Q", title="Limit", format=".0%"),
                 alt.Tooltip("cost:Q", title="Cost per 1,000", format=",.0f"),
                 alt.Tooltip("flagged_share:Q", title="Flagged", format=".1%"),
                 alt.Tooltip("defaults_caught_share:Q", title="Defaults caught", format=".1%")])
    you = alt.Chart(pd.DataFrame({"x": [limit]})).mark_rule(color=theme.RISK["higher"]["color"],
                                                             strokeWidth=2).encode(x="x:Q")
    opt = alt.Chart(pd.DataFrame({"x": [best]})).mark_rule(color=theme.INK_FAINT, strokeDash=[4, 3]).encode(x="x:Q")
    return alt.layer(line, opt, you).properties(height=260)


def _tradeoff_chart(curve: pd.DataFrame, limit: float) -> alt.LayerChart:
    long = curve.melt(id_vars="limit", value_vars=["defaults_caught_share", "flagged_share"],
                      var_name="measure", value_name="share")
    long["measure"] = long["measure"].map({"defaults_caught_share": "Defaults caught",
                                           "flagged_share": "Customers flagged"})
    lines = alt.Chart(long).mark_line(strokeWidth=2).encode(
        x=alt.X("limit:Q", title="Risk limit", axis=alt.Axis(format=".0%")),
        y=alt.Y("share:Q", title="Share", axis=alt.Axis(format=".0%", grid=True)),
        color=alt.Color("measure:N", title=None, scale=alt.Scale(range=theme.SERIES[:2]),
                        legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("measure:N", title="Measure"), alt.Tooltip("limit:Q", title="Limit", format=".0%"),
                 alt.Tooltip("share:Q", title="Share", format=".1%")])
    you = alt.Chart(pd.DataFrame({"x": [limit]})).mark_rule(color=theme.RISK["higher"]["color"],
                                                             strokeWidth=2).encode(x="x:Q")
    return alt.layer(lines, you).properties(height=260)


def _impact(ctx, limit: float) -> None:
    scores = read_artefact(ctx, "explain/scores.parquet")
    ent = entity(ctx)
    ui.section(ctx.t("Impact on the whole portfolio", "Portfolio impact (all accounts, predicted)"),
               f"Applies your limit to every {ctx.ds.entity_label}'s predicted chance of default. Expected defaults "
               "are the sum of predicted chances, so they are estimates, not observed outcomes.")
    if scores is None:
        needs(ctx, "portfolio impact", ["explain"])
        return
    flag = scores["pd"] >= limit
    rows = []
    for name, mask in (("Flagged for review", flag), ("Not flagged", ~flag)):
        r = {"group": name, "n": int(mask.sum()), "share": float(mask.mean()),
             "exp_def": float(scores.loc[mask, "pd"].sum()),
             "rate": float(scores.loc[mask, "pd"].mean()) if mask.any() else float("nan")}
        if "exposure" in scores:
            e = pd.to_numeric(scores["exposure"], errors="coerce")
            r["exposure"] = float(e[mask].sum())
            r["exp_share"] = float(e[mask].sum() / e.sum()) if e.sum() else float("nan")
        rows.append(r)
    t = pd.DataFrame(rows)
    t["exp_def_txt"] = t["exp_def"].map(lambda v: f"{v:,.0f}")
    cols = [ui.Col("group", "Group", "strong"), ui.Col("n", ent.capitalize(), "int"), ui.Col("share", "Share", "share"),
            ui.Col("rate", "Average predicted chance", "pct"), ui.Col("exp_def_txt", "Expected defaults", "nowrap")]
    if "exposure" in t:
        t["exposure_txt"] = t["exposure"].map(lambda v: ui.fmt_money(v, ctx.ds.currency or ""))
        cols += [ui.Col("exposure_txt", "Credit", "nowrap"), ui.Col("exp_share", "Share of credit", "pct")]
    ui.table(t, cols)


def _frozen(ctx, frozen_limit: float, primary: str, loss: float, margin: float) -> None:
    metrics = read_artefact(ctx, "evaluation/test_metrics.parquet")
    with st.expander(f"Held-back test result at the frozen limit ({frozen_limit:.1%})", icon=":material/lock:"):
        if metrics is None:
            ui.note("The final test has not been run yet.")
            return
        m = metrics[metrics["model"] == primary].set_index("metric")["value"]
        ui.key_values({"Model": model_name(ctx, primary),
                       "Customers flagged": ui.fmt_pct(m.get("flagged_share")),
                       "Defaults caught": ui.fmt_pct(m.get("defaults_caught_share")),
                       "Missed defaults": ui.fmt_int(m.get("missed_defaults")),
                       "Good customers flagged": ui.fmt_int(m.get("good_flagged")),
                       "Default rate among not flagged": ui.fmt_pct(m.get("default_rate_not_flagged")),
                       "Cost per 1,000 (frozen assumptions)": f"{m.get('cost_per_1000', float('nan')):,.0f}"})
        ui.note("Measured once on customers held back from all model building. It uses the frozen cost assumptions "
                "and does not change when you move the slider.")
