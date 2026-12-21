"""Risk monitoring: changes in customer data, model performance across partitions, early
warnings and stress scenarios.

What this is and is not: the data covers one observation window per account, so this is
a comparison of populations (partitions, months or periods) and a set of simulated
scenarios. It is not live monitoring of a model in production.

Population Stability Index (PSI) uses bins learned on Train. Common reading:
below 0.10 stable, 0.10 to 0.25 moderate change, 0.25 and above significant change.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from cri import artefacts
from cri.binning import fit_binner
from cri.datasets import Dataset
from cri.db import connect
from cri.logging_setup import get_logger
from cri.modeling import MODELS, load_bundle, risk_band
from cri.partitions import load_unlabelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("monitoring")
PSI_MODERATE, PSI_SIGNIFICANT = 0.10, 0.25
PD_MULTIPLIERS = (1.0, 1.25, 1.5, 2.0)


def psi(expected: pd.Series, actual: pd.Series) -> float:
    cats = sorted(set(expected.dropna().astype(str)) | set(actual.dropna().astype(str)))
    e = expected.astype(str).value_counts(normalize=True).reindex(cats, fill_value=0) + 1e-4
    a = actual.astype(str).value_counts(normalize=True).reindex(cats, fill_value=0) + 1e-4
    e, a = e / e.sum(), a / a.sum()
    return float(((a - e) * np.log(a / e)).sum())


def psi_status(v: float) -> str:
    if v is None or math.isnan(v):
        return "Not measured"
    return "Significant change" if v >= PSI_SIGNIFICANT else ("Moderate change" if v >= PSI_MODERATE else "Stable")


def partition_psi(frame: pd.DataFrame, ds: Dataset, features: list[str], scores: pd.Series) -> pd.DataFrame:
    train = frame[frame["partition"] == "train"]
    rows = []
    for f in features + ["__score__"]:
        if f == "__score__":
            kind, col, label = "numeric", scores, "Predicted risk (primary model)"
        else:
            kind, col, label = ds.feature(f).kind, frame[f], ds.label_of(f)
        b = fit_binner(f, kind, col[train.index], max_bins=10, min_share=0.01)
        binned = pd.Series(b.transform(col), index=frame.index).astype(str)
        for part in ("calibration", "threshold", "test", "unlabelled"):
            sel = frame["partition"] == part
            if sel.sum() < 50:
                continue
            v = psi(binned[train.index], binned[sel])
            rows.append({"feature": f, "label": label, "compared": part, "psi": v, "status": psi_status(v)})
    return pd.DataFrame(rows)


def monthly_behaviour(conn, ds: Dataset) -> pd.DataFrame:
    """UCI: month-by-month repayment behaviour of all accounts (label-free)."""
    from cri.features import object_names

    view = object_names(ds.spec)["monthly"]
    cur = conn.execute(
        f"SELECT period_month, count(*) AS accounts, avg((status >= 1)::int) AS share_late, "
        f"avg((status >= 2)::int) AS share_late_2plus, sum(bill_amt) AS billed, sum(paid_amt) AS paid, "
        f"avg(CASE WHEN bill_amt > 0 THEN least(paid_amt / bill_amt, 5) END) AS mean_paid_ratio "
        f"FROM {view} GROUP BY period_month ORDER BY period_month")
    df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    cur = conn.execute(f"SELECT period_month, bill_amt FROM {view}")
    bills = pd.DataFrame(cur.fetchall(), columns=["period_month", "bill_amt"])
    first = bills[bills["period_month"] == bills["period_month"].min()]["bill_amt"]
    b = fit_binner("bill", "numeric", first, max_bins=10)
    labelled = pd.Series(b.transform(bills["bill_amt"]), index=bills.index).astype(str)
    ref = labelled[first.index]
    df["bill_psi_vs_first"] = [psi(ref, labelled[bills["period_month"] == m]) for m in df["period_month"]]
    df["period_month"] = pd.to_datetime(df["period_month"])
    for c in ("share_late", "share_late_2plus", "billed", "paid", "mean_paid_ratio"):
        df[c] = df[c].astype(float)
    return df


def period_changes(frame: pd.DataFrame, biz: pd.DataFrame, ds: Dataset, features: list[str],
                   scores: pd.Series) -> pd.DataFrame:
    """Uploaded data with a date: each period compared with the first period (label-free)."""
    if "date" not in biz:
        return pd.DataFrame()
    dates = pd.to_datetime(biz.set_index("entity_id")["date"].reindex(frame["entity_id"]), errors="coerce")
    period = dates.dt.to_period("M")
    if period.nunique() > 36:
        period = dates.dt.to_period("Q")
    period.index = frame.index
    periods = sorted(period.dropna().unique())
    if len(periods) < 2:
        return pd.DataFrame()
    first = period == periods[0]
    rows = []
    for f in features + ["__score__"]:
        col = scores if f == "__score__" else frame[f]
        kind = "numeric" if f == "__score__" else ds.feature(f).kind
        b = fit_binner(f, kind, col[first], max_bins=10)
        binned = pd.Series(b.transform(col), index=frame.index).astype(str)
        for per in periods[1:]:
            sel = period == per
            if sel.sum() < 30:
                continue
            rows.append({"feature": f, "label": "Predicted risk" if f == "__score__" else ds.label_of(f),
                         "period": str(per), "psi": psi(binned[first], binned[sel])})
    out = pd.DataFrame(rows)
    vol = period.value_counts().sort_index()
    mean_pd = scores.groupby(period).mean()
    summary = pd.DataFrame({"period": [str(p) for p in vol.index], "accounts": vol.to_numpy(),
                            "mean_pd": [float(mean_pd.get(p, np.nan)) for p in vol.index]})
    return out.merge(summary, on="period", how="right") if not out.empty else summary


def stress(scores: pd.DataFrame, limit: float) -> pd.DataFrame:
    rows = []
    has_exp = "exposure" in scores
    for mult in PD_MULTIPLIERS:
        p = np.clip(scores["pd"].to_numpy() * mult, 0, 1)
        rows.append({"scenario": "Baseline" if mult == 1 else f"Default risk ×{mult:g}", "multiplier": mult,
                     "expected_defaults": float(p.sum()), "expected_default_rate": float(p.mean()),
                     "accounts_over_limit": int((p >= limit).sum()),
                     "share_over_limit": float((p >= limit).mean()),
                     "amount_at_risk": float(np.nansum(p * pd.to_numeric(scores["exposure"], errors="coerce")))
                     if has_exp else math.nan,
                     **{f"band_{b}": int((risk_band(p) == b).sum()) for b in ("Low", "Moderate", "High", "Very high")}})
    return pd.DataFrame(rows)


def factor_shocks(bundle, frame: pd.DataFrame, factors: pd.DataFrame | None, ds: Dataset, limit: float,
                  top: int = 4) -> pd.DataFrame:
    """Sensitivity: each strong numeric factor made worse for every account, others unchanged.

    Counts (whole numbers up to 24, such as months late) move one step in the risky direction,
    within the observed range; other amounts move 20%. Empty values stay empty.
    """
    if factors is None or factors.empty:
        return pd.DataFrame()
    base_p = bundle.predict(frame)[bundle.primary]
    cand = factors[(factors["kind"] == "numeric") & factors["direction"].isin(
        ["Higher values, higher risk", "Higher values, lower risk"]) & factors["feature"].isin(bundle.features)]
    rows = []
    for r in cand.head(top).itertuples():
        shocked = frame.copy()
        x = pd.to_numeric(shocked[r.feature], errors="coerce").astype(float)
        up = r.direction == "Higher values, higher risk"
        ok = x.dropna()
        is_count = len(ok) > 0 and bool((ok == ok.round()).all()) and ok.max() <= 24 and ok.min() >= 0
        if is_count:
            shocked[r.feature] = (x + (1 if up else -1)).clip(ok.min(), ok.max())
            change = f"{'+1' if up else '−1'} for every {ds.entity_label} (within the observed range)"
        else:
            shocked[r.feature] = x * (1.2 if up else 0.8)
            change = f"{'+' if up else '−'}20% for every {ds.entity_label}"
        p = bundle.predict(shocked)[bundle.primary]
        rows.append({"feature": r.feature, "label": r.label, "change": change,
                     "baseline_mean_pd": float(base_p.mean()), "shocked_mean_pd": float(p.mean()),
                     "baseline_over_limit": int((base_p >= limit).sum()), "shocked_over_limit": int((p >= limit).sum())})
    return pd.DataFrame(rows)


def performance_by_partition(base) -> pd.DataFrame:
    rows = []
    cv = _read(base, "models/cv_summary.parquet")
    if cv is not None:
        for r in cv.itertuples():
            rows += [{"model": r.model, "partition": "train_cv", "metric": "roc_auc", "value": r.roc_auc_mean},
                     {"model": r.model, "partition": "train_cv", "metric": "brier", "value": r.brier_mean}]
    pm = _read(base, "models/partition_metrics.parquet")
    if pm is not None:
        rows += pm.to_dict("records")
    tm = _read(base, "evaluation/test_metrics.parquet")
    if tm is not None:
        rows += [{"model": r.model, "partition": "test", "metric": r.metric, "value": r.value}
                 for r in tm.itertuples() if r.metric in ("roc_auc", "brier", "mean_pd", "observed_rate")]
    return pd.DataFrame(rows)


def _read(base, rel):
    path = base / rel
    return pd.read_parquet(path) if path.is_file() else None


def early_warnings(base, drift: pd.DataFrame, perf: pd.DataFrame, scores: pd.DataFrame, ds: Dataset,
                   limit: float) -> pd.DataFrame:
    out = []

    def add(severity, area, title, detail, action):
        out.append({"severity": severity, "area": area, "title": title, "detail": detail, "action": action})

    test = drift[drift["compared"] == "test"] if not drift.empty else drift
    for r in test.itertuples():
        if r.psi >= PSI_SIGNIFICANT:
            add("error", "Customer data", f"{r.label} has shifted significantly",
                f"Stability index {r.psi:.2f} between the analysis sample and the test accounts",
                "Check whether the customer mix or the way this field is recorded has changed")
        elif r.psi >= PSI_MODERATE:
            add("warning", "Customer data", f"{r.label} has shifted moderately",
                f"Stability index {r.psi:.2f}", "Watch this field; re-check models if it keeps moving")
    unl = drift[drift["compared"] == "unlabelled"] if not drift.empty else drift
    for r in unl.itertuples():
        if r.psi >= PSI_MODERATE:
            add("warning", "Customer data", f"{r.label} differs for {ds.entity_plural} without a known outcome",
                f"Stability index {r.psi:.2f}", "Predictions for these accounts rest on a different population")
    if perf is not None and not perf.empty:
        auc = perf[perf["metric"] == "roc_auc"].pivot_table(index="model", columns="partition", values="value")
        if {"train_cv", "test"} <= set(auc.columns):
            for m, r in auc.iterrows():
                drop = r["train_cv"] - r["test"]
                if drop > 0.03:
                    add("warning", "Model performance", f"{m} ranks risk less well on new accounts",
                        f"ROC-AUC {r['train_cv']:.3f} in cross-validation vs {r['test']:.3f} on Test",
                        "Investigate overfitting or a change in the population before relying on it")
        mp = perf[(perf["partition"] == "test") & perf["metric"].isin(["mean_pd", "observed_rate"])]
        if not mp.empty:
            piv = mp.pivot_table(index="model", columns="metric", values="value")
            for m, r in piv.iterrows():
                gap = r.get("mean_pd", np.nan) - r.get("observed_rate", np.nan)
                if abs(gap) > 0.02:
                    add("warning", "Prediction reliability",
                        f"{m} {'over' if gap > 0 else 'under'}-predicts defaults on Test",
                        f"Predicted {r['mean_pd']:.1%} vs observed {r['observed_rate']:.1%}",
                        "Review the calibration before using probabilities for pricing or provisioning")
    findings = _read(base, "dq/findings.parquet")
    if findings is not None:
        known = (findings["check_id"] == "codes.undocumented") & findings["treatment"].fillna("").astype(str).ne("")
        n_warn = int(((findings["severity"] == "warning") & ~known).sum())
        if n_warn:
            add("info", "Data health", f"{n_warn} data-health warnings are recorded",
                "Each has a recorded treatment on the Data Health page", "Review them before relying on results")
    if not scores.empty:
        high = scores["risk_band"].isin(["High", "Very high"])
        share = float(high.mean())
        if share > 0.25:
            add("warning", "Portfolio risk", f"{share:.0%} of {ds.entity_plural} are in the High or Very high band",
                f"Risk limit {limit:.1%}: {int(scores['flagged'].sum()):,} {ds.entity_plural} at or above it",
                "Review lending policy for the groups that drive this share")
    if not out:
        add("pass", "All areas", "No early warnings", "Every monitored measure is within its threshold", "None")
    order = {"error": 0, "warning": 1, "info": 2, "pass": 3}
    return pd.DataFrame(out).sort_values("severity", key=lambda s: s.map(order)).reset_index(drop=True)


def run_monitoring(settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(ds.key)
    bundle, frozen = load_bundle(settings, ds)
    scores = pd.read_parquet(base / "explain" / "scores.parquet") if (base / "explain" / "scores.parquet").is_file() \
        else None
    if scores is None:
        from cri.errors import ArtefactMissingError
        raise ArtefactMissingError("Monitoring needs the scores. Run: python -m cri explain")
    from cri.analysis import _business_frame
    with connect(db, dbname) as conn:
        frame = load_unlabelled(conn, ds, frozen["split_id"])
        frame["partition"] = frame["partition"].fillna("unlabelled")
        monthly = monthly_behaviour(conn, ds) if ds.spec is not None else pd.DataFrame()
        biz = _business_frame(conn, ds)
    score_series = pd.Series(bundle.predict(frame)[bundle.primary], index=frame.index)
    drift = partition_psi(frame, ds, bundle.features, score_series)
    periods = period_changes(frame, biz, ds, bundle.features, score_series)
    perf = performance_by_partition(base)
    factors = _read(base, "analysis/factors.parquet")
    shocks = factor_shocks(bundle, frame, factors, ds, bundle.risk_limit)
    st = stress(scores, bundle.risk_limit)
    warnings = early_warnings(base, drift, perf, scores, ds, bundle.risk_limit)
    artefacts.invalidate_after(base, "monitoring")
    outputs = {"monitoring/psi_partitions.parquet": drift, "monitoring/performance.parquet": perf,
               "monitoring/stress.parquet": st, "monitoring/factor_shocks.parquet": shocks,
               "monitoring/warnings.parquet": warnings}
    if not monthly.empty:
        outputs["monitoring/monthly_behaviour.parquet"] = monthly
    if not periods.empty:
        outputs["monitoring/period_changes.parquet"] = periods
    for rel, df in outputs.items():
        artefacts.write_frame(base, rel, df)
    artefacts.update_manifest(base, "monitoring", {
        "run_id": frozen["run_id"], "warnings": int((warnings["severity"].isin(["error", "warning"])).sum()),
        "source_kind": artefacts.read_manifest(base)["stages"]["split"].get("source_kind")})
    log.info("Monitoring written", extra={"ctx": {"dataset": ds.key, "warnings": len(warnings)}})
    return {"warnings": warnings, "psi": drift}
