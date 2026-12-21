"""Customer Risk Explanation (Business) / Applicant Explainer (Analyst).

What risk does this customer carry, and why? Shows the frozen models' calibrated
predictions, the scorecard's reasons (points lost against the best group of each
characteristic) and the machine-learning model's per-factor contributions (TreeSHAP).
This supports a reviewer's judgement; it does not approve or decline anyone.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri.modeling import RISK_BANDS
from cri.ui import charts
from cri.ui import components as ui
from cri.ui import theme
from cri.ui.data import Context, read_artefact, read_json
from cri.ui.views.common import MODEL_NAMES, entity, model_name, needs, show_bin, start_page

BAND_BADGE = {"Low": "pass", "Moderate": "info", "High": "warning", "Very high": "error"}
PARTITION_TEXT = {
    "train": ("Used to build the models", "The models learned from this customer, so its prediction is not an "
              "independent check."),
    "calibration": ("Used to tune reliability", "Used only to adjust how predictions map to probabilities."),
    "threshold": ("Used to check the risk limit", "Used only to verify the risk limit."),
    "test": ("Never seen by the models", "Held back for the final test: this prediction is a fair example of how "
             "the models behave on new customers."),
    "unlabelled": ("Outcome not known yet", "This customer has no recorded outcome, so the prediction cannot be "
                   "checked yet."),
}


def render() -> None:
    ctx, _ = start_page("explanation")
    if needs(ctx, "customer explanations", ["explain"]):
        return
    scores = read_artefact(ctx, "explain/scores.parquet")
    if scores is None or scores.empty:
        ui.unavailable("Customer explanations", "No customers were scored.")
        return
    frozen = read_json(ctx, "models/frozen.json") or {}
    limit = float(frozen.get("risk_limit", 0.5))
    primary = frozen.get("primary_model", "lightgbm")
    ent = entity(ctx)

    article = "an" if ctx.ds.entity_label[:1] in "aeiou" else "a"
    ui.section(ctx.t(f"Find {article} {ctx.ds.entity_label}", "Select an account"),
               ctx.t(f"Search by ID or narrow the list, then click a row. The list is sorted from highest to lowest "
                     f"predicted risk.", "Sorted by calibrated PD of the primary model; click a row to inspect."))
    c1, c2, c3, c4 = st.columns([1.4, 2.2, 2, 1.6], gap="medium")
    with c1:
        wanted = st.text_input(f"{ctx.ds.entity_label.capitalize()} ID", placeholder="e.g. 1024", key="exp_id")
    with c2:
        bands = st.multiselect("Risk band", [b for b in charts.BAND_ORDER if b in set(scores["risk_band"])],
                               key="exp_band", placeholder="All bands")
    with c3:
        parts = {"Any": None, "Never seen by the models": ["test"], "Not used for training": ["test", "calibration",
                                                                                              "threshold"]}
        if (scores["partition"] == "unlabelled").any():
            parts["Outcome not known yet"] = ["unlabelled"]
        which = st.selectbox("Show", list(parts), index=1, key="exp_part",
                             help="Customers never seen by the models give the fairest picture of how they behave.")
    with c4:
        order = st.selectbox("Sort by", ["Highest risk", "Lowest risk", "Closest to the limit"], key="exp_sort")
    view = scores
    if bands:
        view = view[view["risk_band"].isin(bands)]
    if parts[which]:
        view = view[view["partition"].isin(parts[which])]
    if order == "Highest risk":
        view = view.sort_values("pd", ascending=False)
    elif order == "Lowest risk":
        view = view.sort_values("pd")
    else:
        view = view.iloc[(view["pd"] - limit).abs().argsort()]
    chosen = None
    if wanted.strip():
        hit = scores[scores["entity_id"].astype(str) == wanted.strip()]
        if hit.empty:
            st.warning(f"No {ctx.ds.entity_label} with ID {wanted.strip()} in this dataset.", icon=":material/search_off:")
        else:
            chosen = hit.iloc[0]
    shown = view.head(300)
    listing = pd.DataFrame({"ID": shown["entity_id"].astype(str), "Predicted chance %": shown["pd"] * 100,
                            "Risk band": shown["risk_band"],
                            "Above limit": shown["flagged"].map({True: "Review", False: ""})})
    if "exposure" in shown:
        listing["Credit"] = shown["exposure"]
    listing["Data use"] = shown["partition"].map(lambda p: PARTITION_TEXT.get(p, (p, ""))[0])
    event = st.dataframe(listing, hide_index=True, width="stretch", height=250, on_select="rerun",
                         selection_mode="single-row", key="exp_table",
                         column_config={"Predicted chance %": st.column_config.ProgressColumn(
                             "Predicted chance of default", format="%.1f%%", min_value=0, max_value=100),
                             "Credit": st.column_config.NumberColumn(format="localized")})
    ui.note(f"{len(view):,} {ent} match; the first {len(shown):,} are listed.")
    if chosen is None:
        rows = event.selection.rows if event and event.selection else []
        if rows:
            chosen = shown.iloc[rows[0]]
        elif not view.empty:
            chosen = view.iloc[0]
    if chosen is None:
        ui.note("No customers match these filters.")
        return
    _detail(ctx, chosen, limit, primary)


def _detail(ctx: Context, row: pd.Series, limit: float, primary: str) -> None:
    eid = row["entity_id"]
    pd_v = float(row["pd"])
    band = str(row["risk_band"])
    edges = [0.0] + [u for u, _ in RISK_BANDS]
    names = [n for _, n in RISK_BANDS]
    lo, hi = (edges[names.index(band)], edges[names.index(band) + 1]) if band in names else (None, None)
    ui.section(f"{ctx.ds.entity_label.capitalize()} {eid}",
               PARTITION_TEXT.get(row["partition"], ("", ""))[1])
    avg = None
    kpis = read_artefact(ctx, "eda/portfolio_kpis.parquet")
    if kpis is not None:
        avg = float(kpis.iloc[0]["default_rate"])
    above = pd_v >= limit
    items = [ui.Kpi("Predicted chance of default", ui.fmt_pct(pd_v),
                    f"{model_name(ctx, primary).split(' (')[0]}"
                    + (f" · average {ui.fmt_pct(avg)}" if avg is not None else ""),
                    swatch=charts.BAND_COLORS[charts.BAND_ORDER.index(band)] if band in charts.BAND_ORDER else None),
             ui.Kpi("Risk band", band, "" if lo is None else f"Predicted {ui.fmt_pct(lo, 0)} to {ui.fmt_pct(hi, 0)}"
                    if hi <= 1 else f"Predicted {ui.fmt_pct(lo, 0)} or more"),
             ui.Kpi(ctx.t("Against the lending risk limit", "vs risk limit t*"),
                    "Above: review" if above else "Below", f"Limit {ui.fmt_pct(limit)}",
                    swatch=theme.RISK["higher"]["color"] if above else theme.RISK["lower"]["color"])]
    points = read_artefact(ctx, "explain/scorecard_points.parquet")
    prow = None
    if points is not None:
        m = points[points["entity_id"] == eid]
        if not m.empty:
            prow = m.iloc[0]
            items.append(ui.Kpi("Scorecard points", f"{prow['total_score']:.0f}",
                                "Higher points, lower risk (600 = odds 50:1)"))
    ui.kpi_strip(items)
    if above:
        ui.note("Above the limit means the expected cost of lending to this customer exceeds the expected margin "
                "under the current cost assumptions. It is a prompt for human review, not a decision.")

    left, right = st.columns([1, 1], gap="large")
    with left:
        st.html('<div class="cri-sub">What each model predicts</div>')
        rows = []
        for m in MODEL_NAMES:
            col = f"pd_{m}"
            if col in row and pd.notna(row[col]):
                rows.append({"model": model_name(ctx, m) + (" · primary" if m == primary else ""),
                             "pd": float(row[col])})
        mt = pd.DataFrame(rows)
        if not mt.empty:
            ui.table(mt, [ui.Col("model", "Model", "strong"), ui.Col("pd", "Predicted chance", "pct")],
                     caption="All three are calibrated on separate data. Large disagreement means the case is "
                             "unusual and deserves a closer look.")
            spread = mt["pd"].max() - mt["pd"].min()
            if spread >= 0.15:
                ui.banner("warning", "The models disagree.",
                          f"Their predictions differ by {spread * 100:.0f} percentage points.")
        _reasons(ctx, eid, prow)
    with right:
        _contributions(ctx, eid)
    _facts(ctx, eid)


def _reasons(ctx: Context, eid, prow) -> None:
    reasons = read_artefact(ctx, "explain/reasons.parquet")
    table = read_artefact(ctx, "models/scorecard_points.parquet")
    if reasons is None or prow is None or table is None:
        return
    r = reasons[reasons["entity_id"] == eid]
    if r.empty:
        return
    r = r.iloc[0]
    st.html('<div class="cri-sub">Main reasons for the score</div>')
    lines = []
    for i in (1, 2, 3):
        feat, lost = r.get(f"reason_{i}"), r.get(f"reason_{i}_points_lost")
        if feat is None or pd.isna(feat) or pd.isna(lost) or lost <= 0.5:
            continue
        t = table[table["feature"] == feat]
        mine = t.iloc[(t["points"] - prow[feat]).abs().argsort()].iloc[0]
        best = t.sort_values("points", ascending=False).iloc[0]
        lines.append(f"{ctx.ds.label_of(feat)} is “{show_bin(ctx, feat, mine['bin'])}”: {lost:.0f} points fewer than "
                     f"the best group (“{show_bin(ctx, feat, best['bin'])}”).")
    if lines:
        ui.bullet_list(lines)
    else:
        ui.note("This customer is in the best group, or close to it, on every scorecard characteristic.")


def _contributions(ctx: Context, eid) -> None:
    contrib = read_artefact(ctx, "explain/contributions.parquet")
    values = read_artefact(ctx, "explain/feature_values.parquet")
    if contrib is None:
        return
    c = contrib[contrib["entity_id"] == eid]
    if c.empty:
        return
    c = c.iloc[0].drop(["entity_id", "baseline"], errors="ignore").astype(float)
    top = c.reindex(c.abs().sort_values(ascending=False).index).head(8)
    v = values[values["entity_id"] == eid].iloc[0] if values is not None else None
    data = pd.DataFrame({"feature": top.index, "value": top.values})
    data["label"] = [ctx.ds.label_of(f) for f in data["feature"]]
    data["shown"] = [_fmt_value(ctx, f, v[f]) if v is not None and f in v else "" for f in data["feature"]]
    st.html('<div class="cri-sub">What pushed this prediction up or down</div>')
    theme.chart(charts.contribution_bars(data, title=ctx.t("Effect on predicted risk", "TreeSHAP (log-odds)")),
                key=f"exp_contrib_{eid}")
    ui.note(ctx.t("From the machine-learning model. Bars to the right raised this customer's predicted risk compared "
                  "with a typical customer; bars to the left lowered it. Hover a bar to see the customer's value.",
                  "LightGBM pred_contrib on the raw (uncalibrated) margin; the sum plus the baseline equals the "
                  "raw log-odds. Top 8 by absolute value."))


def _fmt_value(ctx: Context, feature: str, value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return show_bin(ctx, feature, "Not recorded")
    if isinstance(value, float):
        return f"{value:,.2f}" if abs(value) < 100 else f"{value:,.0f}"
    return str(value)


def _facts(ctx: Context, eid) -> None:
    values = read_artefact(ctx, "explain/feature_values.parquet")
    if values is None:
        return
    v = values[values["entity_id"] == eid]
    if v.empty:
        return
    v = v.iloc[0].drop(["entity_id", "partition"], errors="ignore")
    with st.expander("All recorded characteristics for this customer", icon=":material/list_alt:"):
        out = pd.DataFrame({"Characteristic": [ctx.ds.label_of(f) for f in v.index],
                            "Value": [_fmt_value(ctx, f, x) for f, x in v.items()]})
        if ctx.analyst:
            out.insert(1, "Feature", v.index)
        st.dataframe(out, hide_index=True, width="stretch")
