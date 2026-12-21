"""Train-only descriptive analysis for any dataset: portfolio figures, customer groups,
risk factors and statistics.

Label-based results use the Train partition only (through the partition guard), so
nothing learned from the held-back partitions can shape model design. Label-free
figures (counts, amounts) use every account.

Outputs (artefacts/<key>/):
  eda/portfolio_kpis.parquet       headline figures (Train labels; all-account amounts)
  eda/segment_rates.parquet        customer groups with Wilson intervals
  analysis/factors.parquet         one row per risk factor: strength, direction, tests
  analysis/factor_bins.parquet     default rate per bin of every factor
  analysis/correlations.parquet    Spearman correlations between numeric factors
  analysis/distributions.parquet   histogram of each numeric factor by outcome
  analysis/outliers.parquet        values far outside the usual range
  analysis/portfolio_amounts.parquet  label-free amounts for all accounts
  analysis/trend.parquet           default rate and volume by period (when a date exists)
"""

from __future__ import annotations

import math
import uuid

import numpy as np
import pandas as pd
from psycopg import sql
from scipy import stats

from cri import artefacts
from cri.binning import MISSING, bin_table, fit_binner
from cri.datasets import Dataset
from cri.db import apply_migrations, connect
from cri.eda import SMALL_DEFAULTS, SMALL_ROWS, portfolio_kpis, segment_rates, wilson_interval
from cri.errors import ArtefactMissingError, DataValidationError
from cri.logging_setup import get_logger
from cri.partitions import load_labelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("analysis")

ANALYSIS_DIR = "analysis"
MAX_SEGMENT_FACTORS = 12


def strength_of(iv: float) -> str:
    if iv is None or math.isnan(iv):
        return "Not measurable"
    if iv >= 0.5:
        return "Very strong"
    if iv >= 0.3:
        return "Strong"
    if iv >= 0.1:
        return "Moderate"
    if iv >= 0.02:
        return "Weak"
    return "Very weak"


def level_names(ds: Dataset) -> dict[str, str]:
    """Readable names for coded category levels (specification datasets)."""
    if ds.spec is None:
        return {}
    from cri.eda import GROUP_NAMES
    return dict(GROUP_NAMES)


def factor_analysis(frame: pd.DataFrame, ds: Dataset) -> tuple[pd.DataFrame, pd.DataFrame]:
    y = frame["target"].astype(int)
    base = float(y.mean())
    rows, bins = [], []
    for f in ds.features:
        if f.name not in frame:
            continue
        s = frame[f.name]
        binner = fit_binner(f.name, f.kind, s)
        labels = pd.Series(binner.transform(s), index=frame.index)
        tab = bin_table(labels, y)
        iv = float(tab["iv_part"].sum())
        for r in tab.itertuples():
            lo, hi = wilson_interval(int(r.defaults), int(r.accounts))
            bins.append({"feature": f.name, "bin": str(r.bin), "order": int(r.order), "accounts": int(r.accounts),
                         "defaults": int(r.defaults), "default_rate": float(r.rate), "ci_low": lo, "ci_high": hi,
                         "woe": float(r.woe), "share": r.accounts / len(frame),
                         "small_sample": bool(r.accounts < SMALL_ROWS or r.defaults < SMALL_DEFAULTS)})
        # univariate ranking power and a test of association
        auc = rho = p = math.nan
        test = ""
        if f.kind == "numeric":
            x = pd.to_numeric(s, errors="coerce").astype(float)
            ok = x.notna()
            if ok.sum() > 10 and x[ok].nunique() > 1:
                from sklearn.metrics import roc_auc_score
                auc = float(roc_auc_score(y[ok], x[ok]))
                auc = max(auc, 1.0 - auc)          # oriented: ranking power regardless of direction
                rho = float(stats.spearmanr(x[ok], y[ok]).statistic)
                g1, g0 = x[ok & (y == 1)], x[ok & (y == 0)]
                if len(g1) and len(g0):
                    p = float(stats.mannwhitneyu(g1, g0, alternative="two-sided").pvalue)
                    test = "Mann-Whitney U"
        else:
            ct = pd.crosstab(labels, y)
            if ct.shape[0] > 1 and ct.shape[1] == 2:
                p = float(stats.chi2_contingency(ct).pvalue)
                test = "Chi-square"
            woe_map = dict(zip(tab["bin"].astype(str), tab["woe"]))
            score = -labels.astype(str).map(woe_map).astype(float)
            from sklearn.metrics import roc_auc_score
            auc = float(roc_auc_score(y, score)) if score.nunique() > 1 else math.nan
        # an empty value is a real group (for example "no serious delay"), so it can be highest or lowest
        valid = tab[tab["accounts"] >= max(SMALL_ROWS // 5, 30)]
        if valid.empty:
            valid = tab
        hi_row = valid.loc[valid["rate"].idxmax()]
        lo_row = valid.loc[valid["rate"].idxmin()]
        if f.kind == "numeric" and not math.isnan(rho):
            direction = "Higher values, higher risk" if rho > 0.02 else (
                "Higher values, lower risk" if rho < -0.02 else "No clear direction")
        else:
            direction = "Varies by group"
        missing_bin = tab[tab["bin"].astype(str) == MISSING]
        rows.append({
            "feature": f.name, "label": f.label, "kind": f.kind, "family": f.family, "in_base": f.in_base,
            "information_value": iv, "strength": strength_of(iv), "univariate_auc": auc,
            "ranking_power": abs(auc - 0.5) * 2 if not math.isnan(auc) else math.nan,
            "spearman_rho": rho, "test": test, "p_value": p, "direction": direction,
            "highest_bin": str(hi_row["bin"]), "highest_rate": float(hi_row["rate"]),
            "lowest_bin": str(lo_row["bin"]), "lowest_rate": float(lo_row["rate"]),
            "lift": float(hi_row["rate"] / base) if base else math.nan,
            "missing_share": float(s.isna().mean()),
            "missing_rate": float(missing_bin["rate"].iloc[0]) if len(missing_bin) else math.nan,
            "bins": len(tab),
        })
    factors = pd.DataFrame(rows).sort_values("information_value", ascending=False, na_position="last")
    names = level_names(ds)
    if names:
        bins_df = pd.DataFrame(bins)
        bins_df["bin"] = bins_df["bin"].map(lambda b: names.get(b, b))
        factors["highest_bin"] = factors["highest_bin"].map(lambda b: names.get(b, b))
        factors["lowest_bin"] = factors["lowest_bin"].map(lambda b: names.get(b, b))
        factors = factors.sort_values("information_value", ascending=False, na_position="last")
        factors["rank"] = range(1, len(factors) + 1)
        return factors.reset_index(drop=True), bins_df
    factors["rank"] = range(1, len(factors) + 1)
    return factors.reset_index(drop=True), pd.DataFrame(bins)


def generic_segments(frame: pd.DataFrame, ds: Dataset, factors: pd.DataFrame, bins: pd.DataFrame) -> pd.DataFrame:
    """Customer groups for datasets without a curated segment list: the strongest factors."""
    top = factors.head(MAX_SEGMENT_FACTORS)
    rows = []
    for f in top.itertuples():
        b = bins[bins["feature"] == f.feature].sort_values("order")
        for r in b.itertuples():
            rows.append({"segment": f.feature, "segment_title": f.label,
                         "segment_description": f"{f.label}, grouped from the analysis sample",
                         "level": r.bin, "level_order": r.order, "accounts": r.accounts, "defaults": r.defaults,
                         "share_of_accounts": r.share, "default_rate": r.default_rate, "ci_low": r.ci_low,
                         "ci_high": r.ci_high, "small_sample": r.small_sample})
    return pd.DataFrame(rows)


def correlations(frame: pd.DataFrame, ds: Dataset) -> pd.DataFrame:
    nums = [f.name for f in ds.features if f.kind == "numeric" and f.name in frame
            and frame[f.name].nunique(dropna=True) > 2]
    cols = nums + ["target"]
    corr = frame[cols].apply(pd.to_numeric, errors="coerce").corr(method="spearman", min_periods=30)
    long = corr.stack(future_stack=True).rename("rho").reset_index()
    long.columns = ["a", "b", "rho"]
    return long


def distributions(frame: pd.DataFrame, ds: Dataset, bins: int = 24) -> pd.DataFrame:
    rows = []
    for f in ds.features:
        if f.kind != "numeric" or f.name not in frame:
            continue
        x = pd.to_numeric(frame[f.name], errors="coerce").astype(float)
        ok = x.notna()
        if ok.sum() < 10 or x[ok].nunique() < 2:
            continue
        lo, hi = np.quantile(x[ok], [0.01, 0.99])
        if lo == hi:
            lo, hi = float(x[ok].min()), float(x[ok].max())
        if lo == hi:
            continue
        edges = np.linspace(lo, hi, bins + 1)
        clipped = x[ok].clip(lo, hi)
        for outcome in (0, 1):
            sel = clipped[frame.loc[ok, "target"] == outcome]
            counts, _ = np.histogram(sel, bins=edges)
            total = max(len(sel), 1)
            for i, c in enumerate(counts):
                rows.append({"feature": f.name, "outcome": "Defaulted" if outcome else "Did not default",
                             "bin_start": edges[i], "bin_end": edges[i + 1], "count": int(c),
                             "share": c / total})
    return pd.DataFrame(rows)


def outliers(frame: pd.DataFrame, ds: Dataset) -> pd.DataFrame:
    rows = []
    for f in ds.features:
        if f.kind != "numeric" or f.name not in frame:
            continue
        x = pd.to_numeric(frame[f.name], errors="coerce").astype(float).dropna()
        if x.nunique() < 3:
            continue
        q1, q3 = x.quantile([0.25, 0.75])
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lo, hi = q1 - 3 * iqr, q3 + 3 * iqr
        n_lo, n_hi = int((x < lo).sum()), int((x > hi).sum())
        sel = frame.loc[x.index]
        y_out = sel.loc[(x < lo) | (x > hi), "target"]
        rows.append({"feature": f.name, "label": f.label, "q1": float(q1), "median": float(x.median()),
                     "q3": float(q3), "lower_fence": float(lo), "upper_fence": float(hi), "below": n_lo,
                     "above": n_hi, "share": (n_lo + n_hi) / len(x), "min": float(x.min()), "max": float(x.max()),
                     "outlier_default_rate": float(y_out.mean()) if len(y_out) else math.nan})
    return pd.DataFrame(rows)


def _business_frame(conn, ds: Dataset) -> pd.DataFrame:
    """Label-free business fields for every account (amounts, date) plus its partition."""
    cols = {k: v for k, v in ds.business.items() if k in ("exposure", "balance", "income", "date", "age")}
    select = [sql.SQL("r.{} AS entity_id").format(sql.Identifier(ds.id_column))]
    for k, col in cols.items():
        select.append(sql.SQL("r.{} AS {}").format(sql.Identifier(col), sql.Identifier(k)))
    q = sql.SQL("SELECT {} FROM {} r").format(sql.SQL(", ").join(select), sql.Identifier("raw", ds.raw_table))
    cur = conn.execute(q)
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


def amounts_summary(biz: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for k in ("exposure", "balance", "income", "age"):
        if k in biz:
            x = pd.to_numeric(biz[k], errors="coerce").astype(float)
            rows.append({"field": k, "accounts": int(x.notna().sum()), "total": float(x.sum()),
                         "median": float(x.median()) if x.notna().any() else math.nan,
                         "mean": float(x.mean()) if x.notna().any() else math.nan,
                         "p90": float(x.quantile(0.9)) if x.notna().any() else math.nan})
    return pd.DataFrame(rows)


def trend(frame: pd.DataFrame, biz: pd.DataFrame) -> pd.DataFrame:
    if "date" not in biz:
        return pd.DataFrame()
    dates = pd.to_datetime(biz.set_index("entity_id")["date"], errors="coerce")
    period = dates.dt.to_period("M")
    span = period.dropna().nunique()
    if span > 36:
        period = dates.dt.to_period("Q")
    volume = period.value_counts().sort_index()
    train = frame.set_index("entity_id")
    tp = period.reindex(train.index)
    rates = train.groupby(tp)["target"].agg(["size", "sum"])
    rows = []
    for per, n_all in volume.items():
        n = int(rates["size"].get(per, 0))
        k = int(rates["sum"].get(per, 0))
        lo, hi = wilson_interval(k, n) if n else (math.nan, math.nan)
        rows.append({"period": str(per), "period_start": per.start_time, "accounts_all": int(n_all),
                     "train_accounts": n, "defaults": k, "default_rate": k / n if n else math.nan,
                     "ci_low": lo, "ci_high": hi, "small_sample": n < SMALL_ROWS or k < SMALL_DEFAULTS})
    return pd.DataFrame(rows)


def run_analysis(settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(ds.key)
    stages = artefacts.read_manifest(base).get("stages", {})
    split, feats = stages.get("split"), stages.get("features")
    if not split or not feats:
        raise ArtefactMissingError("The analysis needs the split and the feature build. Run the earlier stages.")
    if split.get("ingest_run_id") != feats.get("ingest_run_id"):
        raise DataValidationError("Split and features come from different loads. Re-run both.")
    with connect(db, dbname) as conn:
        apply_migrations(conn, settings.migrations_dir)
        frame = load_labelled(conn, ds, split["split_id"], ["train"], purpose="analysis: groups, factors, statistics")
        if frame.empty:
            raise DataValidationError("The Train partition is empty")
        biz = _business_frame(conn, ds)
        factors, bins = factor_analysis(frame, ds)
        if ds.spec is not None:
            segs = segment_rates(frame, ds.spec)
            kpis = portfolio_kpis(frame)
        else:
            segs = generic_segments(frame, ds, factors, bins)
            n, k = len(frame), int(frame["target"].sum())
            lo, hi = wilson_interval(k, n)
            kpis = pd.DataFrame([{"accounts": n, "defaults": k, "default_rate": k / n, "ci_low": lo, "ci_high": hi}])
        amounts = amounts_summary(biz)
        kpis["all_accounts"] = len(biz)
        for r in amounts.itertuples():
            kpis[f"{r.field}_total"] = r.total
            kpis[f"{r.field}_median"] = r.median
        analysis_id = str(uuid.uuid4())
        with conn.transaction():
            conn.execute(
                "INSERT INTO meta.analysis_runs (analysis_id, dataset_key, split_id, partitions, accounts, defaults) "
                "VALUES (%s, %s, %s, ARRAY['train'], %s, %s)",
                (analysis_id, ds.key, split["split_id"], len(frame), int(frame["target"].sum())))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO meta.risk_factors (analysis_id, feature, information_value, univariate_auc, "
                    "spearman_rho, test_name, p_value, strength, direction) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    [(analysis_id, r.feature, _num(r.information_value), _num(r.univariate_auc),
                      _num(r.spearman_rho), r.test or None, _num(r.p_value), r.strength, r.direction)
                     for r in factors.itertuples()])
    tr = trend(frame, biz)
    outputs = {
        "eda/portfolio_kpis.parquet": kpis, "eda/segment_rates.parquet": segs,
        f"{ANALYSIS_DIR}/factors.parquet": factors, f"{ANALYSIS_DIR}/factor_bins.parquet": bins,
        f"{ANALYSIS_DIR}/correlations.parquet": correlations(frame, ds),
        f"{ANALYSIS_DIR}/distributions.parquet": distributions(frame, ds),
        f"{ANALYSIS_DIR}/outliers.parquet": outliers(frame, ds),
        f"{ANALYSIS_DIR}/portfolio_amounts.parquet": amounts,
    }
    if not tr.empty:
        outputs[f"{ANALYSIS_DIR}/trend.parquet"] = tr
    for rel, df in outputs.items():
        artefacts.write_frame(base, rel, df)
    record = {"analysis_id": analysis_id, "partitions": ["train"], "split_id": split["split_id"],
              "split_sha256": split["sha256"], "feature_build_id": feats["build_id"], "accounts": len(frame),
              "source_kind": split.get("source_kind"), "has_trend": not tr.empty}
    artefacts.update_manifest(base, "eda", {**record, "eda_id": analysis_id})
    artefacts.update_manifest(base, "analysis", record)
    log.info("Analysis written", extra={"ctx": {"dataset": ds.key, "analysis_id": analysis_id,
                                                "accounts": len(frame)}})
    return {"analysis_id": analysis_id, "factors": factors, "kpis": kpis, "segments": segs}


def _num(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
