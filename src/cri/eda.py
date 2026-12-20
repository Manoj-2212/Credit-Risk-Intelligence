"""Train-only exploratory analysis for the Portfolio Overview module.

Label-aware analysis informs feature and model design, so it may only look at the
Train partition (Blueprint v3, section 5.5). Rows come from partitions.load_labelled,
which refuses the Test partition; a test also proves that changing labels outside Train
does not change any number produced here.

Every default rate carries a Wilson 95% interval. Segments smaller than 500 accounts or
30 defaults are flagged as small samples (reporting rule, not a significance test).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from cri import artefacts
from cri.db import connect
from cri.errors import ArtefactMissingError, DataValidationError
from cri.features import EDA_FILES
from cri.logging_setup import get_logger
from cri.partitions import load_labelled
from cri.settings import DatabaseSettings, Settings
from cri.spec import DatasetSpec

log = get_logger("eda")
Z95 = 1.959963984540054
SMALL_ROWS, SMALL_DEFAULTS = 500, 30


def wilson_interval(defaults: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion. Better than the normal approximation
    near 0 or 1 and for small n; never leaves [0, 1]."""
    if n <= 0:
        return (math.nan, math.nan)
    p = defaults / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo, hi = max(0.0, centre - half), min(1.0, centre + half)
    # Exact bounds at the edges (removes floating-point residue such as 0.9999999999999999).
    return (0.0 if defaults == 0 else lo, 1.0 if defaults == n else hi)


@dataclass(frozen=True)
class Segment:
    key: str
    title: str
    description: str
    assign: Callable[[pd.DataFrame, dict], pd.Series]   # returns ordered categorical labels


def _cut(values: pd.Series, edges: list[float], labels: list[str], missing: str | None = None) -> pd.Series:
    out = pd.cut(values.astype("float64"), bins=edges, labels=labels, right=False, include_lowest=True)
    if missing:
        out = out.cat.add_categories([missing]).fillna(missing)
    return out


def _limit_bands(frame: pd.DataFrame, ctx: dict) -> pd.Series:
    edges = ctx["limit_edges"]
    labels = [f"{_k(lo)} to {_k(hi)}" for lo, hi in zip(edges[:-1], edges[1:])]
    labels[-1] = f"{_k(edges[-2])} and above"
    bins = [-np.inf] + edges[1:-1] + [np.inf]
    return _cut(frame["credit_limit"], bins, labels)


def _k(value: float) -> str:
    return f"NT${value / 1000:,.0f}k"


def _group(column: str, order: list[str], names: dict[str, str]) -> Callable:
    def assign(frame: pd.DataFrame, ctx: dict) -> pd.Series:
        present = [o for o in order if o in set(frame[column].dropna())]
        return pd.Categorical(frame[column].map(lambda v: names.get(v, v)),
                              categories=[names.get(o, o) for o in present], ordered=True)
    return assign


GROUP_NAMES = {
    "graduate_school": "Graduate school", "university": "University", "high_school": "High school",
    "other_unknown": "Other / unknown", "married": "Married", "single": "Single",
    "no_consumption": "No consumption (−2)", "paid_duly": "Paid duly (−1)", "revolving": "Revolving (0)",
    "delay_1": "1 month late", "delay_2": "2 months late", "delay_3plus": "3+ months late",
}


def segments(spec: DatasetSpec) -> list[Segment]:
    status_order = list(spec.codesets[spec.column(_status_col(spec)).codeset].groups)
    edu = spec.codesets[spec.column("education").codeset].groups if "education" in spec.features.get(
        "profile_categoricals", []) else {}
    mar = spec.codesets[spec.column("marital_status").codeset].groups if "marital_status" in spec.features.get(
        "profile_categoricals", []) else {}
    segs = [
        Segment("credit_limit", "Credit limit", "Quintile bands of the credit limit, edges from Train",
                _limit_bands),
        Segment("status_latest", "Latest repayment status", "Repayment status in the latest month",
                _group("status_latest_group", status_order, GROUP_NAMES)),
        Segment("max_delay_6m", "Worst delay in 6 months", "Longest payment delay over the six months",
                lambda f, c: _cut(f["max_delay_6m"], [-np.inf, 1, 2, 3, np.inf],
                                  ["No delay", "1 month", "2 months", "3+ months"])),
        Segment("utilisation", "Utilisation (latest)", "Latest bill as a share of the credit limit",
                lambda f, c: _cut(f["utilisation_latest"], [-np.inf, 1e-12, 0.25, 0.5, 0.75, 1.0, np.inf],
                                  ["Zero or credit", "Up to 25%", "25–50%", "50–75%", "75–100%", "Over limit"])),
        Segment("payment_ratio", "Average payment ratio", "Payment as a share of the bill it settles",
                lambda f, c: _cut(f["payment_ratio_avg"], [-np.inf, 0.1, 0.5, 1.0, np.inf],
                                  ["Under 10%", "10–50%", "50–100%", "100% or more"], missing="No bill to pay")),
        Segment("inactive", "Inactive months", "Months with no bill and no payment",
                lambda f, c: _cut(f["months_inactive_6m"], [-np.inf, 1, 6, np.inf],
                                  ["Active every month", "1–5 inactive", "Inactive all 6"])),
    ]
    if edu:
        segs.append(Segment("education", "Education", "Declared education, grouped",
                            _group("education_group", list(edu), GROUP_NAMES)))
    if mar:
        segs.append(Segment("marital_status", "Marital status", "Declared marital status, grouped",
                            _group("marital_status_group", list(mar), GROUP_NAMES)))
    return segs


def _status_col(spec: DatasetSpec) -> str:
    group = spec.features["status_group"]
    return next(c.name for c in spec.by_role("monthly") if c.group == group)


def segment_rates(frame: pd.DataFrame, spec: DatasetSpec) -> pd.DataFrame:
    edges = np.unique(np.quantile(frame["credit_limit"].astype(float), [0, .2, .4, .6, .8, 1])).tolist()
    ctx = {"limit_edges": edges}
    n_total = len(frame)
    rows = []
    for seg in segments(spec):
        labels = pd.Series(seg.assign(frame, ctx), index=frame.index)
        cats = list(labels.cat.categories)
        for order, level in enumerate(cats):
            mask = labels == level
            n = int(mask.sum())
            k = int(frame.loc[mask, "target"].sum())
            lo, hi = wilson_interval(k, n)
            rows.append({
                "segment": seg.key, "segment_title": seg.title, "segment_description": seg.description,
                "level": str(level), "level_order": order, "accounts": n, "defaults": k,
                "share_of_accounts": n / n_total if n_total else math.nan,
                "default_rate": k / n if n else math.nan, "ci_low": lo, "ci_high": hi,
                "small_sample": n < SMALL_ROWS or k < SMALL_DEFAULTS,
            })
        unassigned = int(labels.isna().sum())
        if unassigned:
            raise DataValidationError(f"Segment '{seg.key}' left {unassigned} accounts unassigned")
    return pd.DataFrame(rows)


def portfolio_kpis(frame: pd.DataFrame) -> pd.DataFrame:
    n = len(frame)
    k = int(frame["target"].sum())
    lo, hi = wilson_interval(k, n)
    return pd.DataFrame([{
        "accounts": n, "defaults": k, "default_rate": k / n, "ci_low": lo, "ci_high": hi,
        "total_limit": float(frame["credit_limit"].sum()),
        "median_limit": float(frame["credit_limit"].median()),
        "median_utilisation": float(frame["utilisation_latest"].median()),
        "share_delayed_latest": float((frame["delay_months_latest"] > 0).mean()),
        "share_inactive_all": float((frame["months_inactive_6m"] == 6).mean()),
    }])


def run_eda(settings: Settings, db: DatabaseSettings, spec: DatasetSpec, *, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(spec.key)
    stages = artefacts.read_manifest(base).get("stages", {})
    split, feats = stages.get("split"), stages.get("features")
    if not split or not feats:
        raise ArtefactMissingError("Train-only analysis needs the split and the feature build. "
                                   "Run: python -m cri split, then python -m cri features")
    if split.get("ingest_run_id") != feats.get("ingest_run_id"):
        raise DataValidationError("Split and features come from different ingestion runs. Re-run both.")
    with connect(db, dbname) as conn:
        frame = load_labelled(conn, spec, split["split_id"], ["train"], purpose="eda: portfolio overview")
        if frame.empty:
            raise DataValidationError("The Train partition is empty")
        rates = segment_rates(frame, spec)
        kpis = portfolio_kpis(frame)
        eda_id = str(uuid.uuid4())
        with conn.transaction():
            conn.execute(
                "INSERT INTO meta.eda_runs (eda_id, dataset_key, split_id, feature_build_id, partitions, accounts, "
                "defaults) VALUES (%s, %s, %s, %s, ARRAY['train'], %s, %s)",
                (eda_id, spec.key, split["split_id"], feats["build_id"], len(frame), int(frame["target"].sum())))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO meta.eda_segment_rates (eda_id, segment, level, level_order, accounts, defaults, "
                    "default_rate, ci_low, ci_high, small_sample) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [(eda_id, r.segment, r.level, r.level_order, r.accounts, r.defaults,
                      None if math.isnan(r.default_rate) else r.default_rate,
                      None if math.isnan(r.ci_low) else r.ci_low, None if math.isnan(r.ci_high) else r.ci_high,
                      bool(r.small_sample)) for r in rates.itertuples()])
    artefacts.write_frame(base, EDA_FILES[0], rates)
    artefacts.write_frame(base, EDA_FILES[1], kpis)
    artefacts.update_manifest(base, "eda", {
        "eda_id": eda_id, "partitions": ["train"], "split_id": split["split_id"], "split_sha256": split["sha256"],
        "feature_build_id": feats["build_id"], "accounts": len(frame), "source_kind": split.get("source_kind"),
    })
    log.info("Train-only analysis written", extra={"ctx": {"eda_id": eda_id, "accounts": len(frame)}})
    return {"eda_id": eda_id, "rates": rates, "kpis": kpis}
