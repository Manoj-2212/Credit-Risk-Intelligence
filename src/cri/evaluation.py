"""The single, guarded evaluation on the Test partition.

Preconditions: a frozen model bundle whose hash matches its record, and no earlier Test
evaluation of that run. The Test partition is requested with final_evaluation=True,
which the partition guard logs. Results carry 2,000-sample row-bootstrap 95% intervals,
and the paired differences between models use the same resamples.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import rankdata
from sklearn.metrics import brier_score_loss, precision_recall_curve, roc_auc_score, roc_curve

from cri import artefacts
from cri.datasets import Dataset
from cri.db import connect
from cri.eda import wilson_interval
from cri.errors import CRIError, DataValidationError
from cri.logging_setup import get_logger
from cri.modeling import MODELS, band_edges, expected_cost, load_bundle, risk_band
from cri.partitions import load_labelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("evaluation")
N_BOOT = 2000
PAIRS = (("lightgbm", "logistic"), ("lightgbm", "scorecard"), ("logistic", "scorecard"))


class AlreadyEvaluatedError(CRIError):
    """This frozen run has already been evaluated on Test."""


def _fast_auc(y: np.ndarray, p: np.ndarray) -> float:
    """ROC-AUC from average ranks (Mann-Whitney), equal to sklearn's value, faster in a loop."""
    ranks = rankdata(p)
    n1 = y.sum()
    n0 = len(y) - n1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def bootstrap(y: np.ndarray, preds: dict[str, np.ndarray], limit: float, loss: float, margin: float,
              n_boot: int = N_BOOT, seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    n = len(y)
    samples = {m: {"roc_auc": [], "brier": [], "cost_per_1000": []} for m in preds}
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        yy = y[idx]
        if yy.min() == yy.max():
            continue
        for m, p in preds.items():
            pp = p[idx]
            samples[m]["roc_auc"].append(_fast_auc(yy, pp))
            samples[m]["brier"].append(float(np.mean((pp - yy) ** 2)))
            samples[m]["cost_per_1000"].append(expected_cost(pp, yy, limit, loss, margin)["cost_per_1000"])
    ci = []
    for m, d in samples.items():
        for k, v in d.items():
            lo, hi = np.quantile(v, [0.025, 0.975])
            ci.append({"model": m, "metric": k, "ci_low": float(lo), "ci_high": float(hi)})
    diffs = []
    for a, b in PAIRS:
        if a in samples and b in samples:
            for k in ("roc_auc", "brier", "cost_per_1000"):
                d = np.asarray(samples[a][k]) - np.asarray(samples[b][k])
                lo, hi = np.quantile(d, [0.025, 0.975])
                diffs.append({"model_a": a, "model_b": b, "metric": k, "ci_low": float(lo), "ci_high": float(hi)})
    return pd.DataFrame(ci), pd.DataFrame(diffs)


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> pd.DataFrame:
    edges = np.unique(np.quantile(p, np.linspace(0, 1, bins + 1)))
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, len(edges) - 2)
    rows = []
    for b in range(len(edges) - 1):
        sel = idx == b
        n, k = int(sel.sum()), int(y[sel].sum())
        if not n:
            continue
        lo, hi = wilson_interval(k, n)
        rows.append({"bin": b + 1, "accounts": n, "mean_predicted": float(p[sel].mean()), "observed": k / n,
                     "ci_low": lo, "ci_high": hi})
    return pd.DataFrame(rows)


def calibration_line(y: np.ndarray, p: np.ndarray) -> tuple[float, float]:
    logit = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
    fit = sm.GLM(y, sm.add_constant(logit), family=sm.families.Binomial()).fit()
    return float(fit.params[0]), float(fit.params[1])


def run_evaluation(settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(ds.key)
    bundle, frozen = load_bundle(settings, ds)
    run_id = frozen["run_id"]
    loss, margin = frozen["settings"]["loss"], frozen["settings"]["margin"]
    with connect(db, dbname) as conn:
        row = conn.execute("SELECT test_evaluated_at, frozen_sha256 FROM meta.model_runs WHERE run_id = %s",
                           (run_id,)).fetchone()
        if row is None:
            raise DataValidationError("The frozen model run is not recorded in the database. Retrain the models.")
        if row[1] != frozen["bundle_sha256"]:
            raise DataValidationError("The model bundle differs from the database record. Retrain the models.")
        if row[0] is not None:
            raise AlreadyEvaluatedError(
                f"Run {run_id} was already evaluated on Test at {row[0]:%Y-%m-%d %H:%M} UTC. Test is read once; "
                "retrain to create a new run if the models change.")
        test = load_labelled(conn, ds, frozen["split_id"], ["test"], purpose="final evaluation of frozen run "
                             + run_id, final_evaluation=True)
        if test.empty or test["target"].nunique() < 2:
            raise DataValidationError("The Test partition needs both defaults and non-defaults")
        y = test["target"].astype(int).to_numpy()
        preds = bundle.predict(test)
        limit = bundle.risk_limit

        metrics, curves, rel, bands = [], [], [], []
        for m in MODELS:
            p = preds[m]
            ic, sl = calibration_line(y, p)
            cost = expected_cost(p, y, limit, loss, margin)
            values = {"roc_auc": roc_auc_score(y, p), "brier": brier_score_loss(y, p), "mean_pd": float(p.mean()),
                      "observed_rate": float(y.mean()), "calibration_intercept": ic, "calibration_slope": sl,
                      **{k: v for k, v in cost.items()}}
            metrics += [{"model": m, "metric": k, "value": float(v)} for k, v in values.items()]
            fpr, tpr, _ = roc_curve(y, p)
            keep = np.unique(np.linspace(0, len(fpr) - 1, min(len(fpr), 250)).astype(int))
            curves.append(pd.DataFrame({"model": m, "curve": "roc", "x": fpr[keep], "y": tpr[keep]}))
            prec, rec, _ = precision_recall_curve(y, p)
            keep = np.unique(np.linspace(0, len(prec) - 1, min(len(prec), 250)).astype(int))
            curves.append(pd.DataFrame({"model": m, "curve": "pr", "x": rec[keep], "y": prec[keep]}))
            rel.append(reliability(y, p).assign(model=m))
            band = risk_band(p)
            for name, lo, hi in band_edges():
                sel = band == name
                n, k = int(sel.sum()), int(y[sel].sum())
                ci = wilson_interval(k, n) if n else (math.nan, math.nan)
                bands.append({"model": m, "band": name, "pd_from": lo, "pd_to": hi, "accounts": n, "defaults": k,
                              "observed": k / n if n else math.nan, "ci_low": ci[0], "ci_high": ci[1],
                              "mean_predicted": float(p[sel].mean()) if n else math.nan})
        ci, diffs = bootstrap(y, preds, limit, loss, margin)
        metric_frame = pd.DataFrame(metrics).merge(ci, on=["model", "metric"], how="left")
        point = metric_frame.set_index(["model", "metric"])["value"]
        diffs["difference"] = [point[(r.model_a, r.metric)] - point[(r.model_b, r.metric)] for r in diffs.itertuples()]

        with conn.transaction():
            updated = conn.execute("UPDATE meta.model_runs SET test_evaluated_at = now() WHERE run_id = %s AND "
                                   "test_evaluated_at IS NULL", (run_id,)).rowcount
            if updated != 1:
                raise AlreadyEvaluatedError("Another process evaluated this run on Test first.")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO meta.model_metrics (run_id, model, partition, metric, value, ci_low, ci_high) "
                    "VALUES (%s, %s, 'test', %s, %s, %s, %s)",
                    [(run_id, r.model, r.metric, _num(r.value), _num(r.ci_low), _num(r.ci_high))
                     for r in metric_frame.itertuples()])

    artefacts.invalidate_after(base, "evaluation")
    artefacts.write_frame(base, "evaluation/test_metrics.parquet", metric_frame)
    artefacts.write_frame(base, "evaluation/paired_differences.parquet", diffs)
    artefacts.write_frame(base, "evaluation/curves.parquet", pd.concat(curves, ignore_index=True))
    artefacts.write_frame(base, "evaluation/reliability.parquet", pd.concat(rel, ignore_index=True))
    artefacts.write_frame(base, "evaluation/risk_bands.parquet", pd.DataFrame(bands))
    artefacts.update_manifest(base, "evaluation", {
        "run_id": run_id, "bundle_sha256": frozen["bundle_sha256"], "accounts": len(test),
        "defaults": int(y.sum()), "bootstrap": N_BOOT, "risk_limit": limit, "primary_model": bundle.primary,
        "partitions_read": ["test"], "source_kind": artefacts.read_manifest(base)["stages"]["split"].get("source_kind")})
    log.info("Final evaluation written", extra={"ctx": {"dataset": ds.key, "run_id": run_id, "accounts": len(test)}})
    return {"run_id": run_id, "metrics": metric_frame, "differences": diffs}


def _num(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
