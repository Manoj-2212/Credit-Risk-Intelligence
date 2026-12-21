"""Scores and explanations for every account, from the frozen model bundle.

Scoring needs no labels, so every account is scored (including accounts whose outcome
is not known yet in uploaded data). Outputs:
  explain/scores.parquet           calibrated probability of default per model, risk band, flag
  explain/feature_values.parquet   the inputs each explanation refers to
  explain/scorecard_points.parquet points per characteristic and total score
  explain/reasons.parquet          top three reason codes (largest shortfall from best points)
  explain/contributions.parquet    LightGBM TreeSHAP contributions (log-odds)
  explain/importance.parquet       mean absolute contribution per factor (Test accounts)
"""

from __future__ import annotations


import numpy as np
import pandas as pd

from cri import artefacts
from cri.analysis import _business_frame
from cri.datasets import Dataset
from cri.db import connect
from cri.logging_setup import get_logger
from cri.modeling import MODELS, load_bundle, risk_band
from cri.partitions import load_unlabelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("explain")


def run_explain(settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(ds.key)
    bundle, frozen = load_bundle(settings, ds)
    with connect(db, dbname) as conn:
        frame = load_unlabelled(conn, ds, frozen["split_id"])
        biz = _business_frame(conn, ds)
    frame["partition"] = frame["partition"].fillna("unlabelled")
    preds = bundle.predict(frame)
    scores = pd.DataFrame({"entity_id": frame["entity_id"].to_numpy(), "partition": frame["partition"].to_numpy()})
    for m in MODELS:
        scores[f"pd_{m}"] = preds[m]
    primary = preds[bundle.primary]
    scores["pd"] = primary
    scores["risk_band"] = risk_band(primary)
    scores["flagged"] = primary >= bundle.risk_limit
    scores = scores.merge(biz, on="entity_id", how="left")
    if "exposure" in scores:
        scores["amount_at_risk"] = scores["pd"] * pd.to_numeric(scores["exposure"], errors="coerce")

    sc = bundle.scorecard
    points = sc.points(frame)
    table = sc.points_table()
    best = table.groupby("feature")["points"].max()
    shortfall = best[points.columns].to_numpy()[None, :] - points.to_numpy()
    order = np.argsort(-shortfall, axis=1)[:, :3]
    reasons = pd.DataFrame({"entity_id": frame["entity_id"].to_numpy()})
    cols = np.asarray(points.columns)
    for k in range(3):
        if k >= order.shape[1]:          # fewer than three characteristics in the scorecard
            reasons[f"reason_{k + 1}"] = None
            reasons[f"reason_{k + 1}_points_lost"] = np.nan
            continue
        idx = order[:, k]
        gap = shortfall[np.arange(len(idx)), idx]
        reasons[f"reason_{k + 1}"] = np.where(gap > 0.5, cols[idx], None)
        reasons[f"reason_{k + 1}_points_lost"] = np.where(gap > 0.5, gap, np.nan)
    points_out = points.copy()
    points_out.insert(0, "entity_id", frame["entity_id"].to_numpy())
    points_out["total_score"] = points.sum(axis=1).to_numpy()

    contrib = bundle.contributions(frame)
    contrib.insert(0, "entity_id", frame["entity_id"].to_numpy())
    test_rows = (frame["partition"] == "test").to_numpy()
    ref = contrib.loc[test_rows] if test_rows.any() else contrib
    importance = pd.DataFrame({"feature": bundle.features,
                               "mean_abs_contribution": [float(ref[f].abs().mean()) for f in bundle.features]})
    importance["share"] = importance["mean_abs_contribution"] / importance["mean_abs_contribution"].sum()
    importance = importance.sort_values("share", ascending=False)

    values = frame[["entity_id", "partition"] + bundle.features].copy()
    with connect(db, dbname) as conn:
        with conn.transaction():
            conn.execute("DELETE FROM meta.account_scores WHERE run_id = %s", (frozen["run_id"],))
            with conn.cursor() as cur:
                with cur.copy("COPY meta.account_scores (run_id, entity_id, model, pd, risk_band) FROM STDIN") as cp:
                    bands = {m: risk_band(preds[m]) for m in MODELS}
                    for m in MODELS:
                        for eid, p, b in zip(scores["entity_id"], preds[m], bands[m]):
                            cp.write_row((frozen["run_id"], int(eid), m, float(p), b))
    artefacts.invalidate_after(base, "explain")
    for rel, df in {"explain/scores.parquet": scores, "explain/feature_values.parquet": values,
                    "explain/scorecard_points.parquet": points_out, "explain/reasons.parquet": reasons,
                    "explain/contributions.parquet": contrib, "explain/importance.parquet": importance}.items():
        artefacts.write_frame(base, rel, df)
    artefacts.update_manifest(base, "explain", {
        "run_id": frozen["run_id"], "accounts": len(scores), "primary_model": bundle.primary,
        "risk_limit": bundle.risk_limit, "flagged": int(scores["flagged"].sum()),
        "source_kind": artefacts.read_manifest(base)["stages"]["split"].get("source_kind")})
    log.info("Scores and explanations written", extra={"ctx": {"dataset": ds.key, "accounts": len(scores)}})
    return {"scores": scores, "importance": importance}
