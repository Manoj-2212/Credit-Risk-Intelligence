"""Read saved results and shape them for the interface.

Everything here reads artefacts written by the pipeline. Figures that describe model
performance come only from partitions the models did not learn from; figures computed
on every customer (predicted risk, exposure) say so in their labels.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from cri import artefacts
from cri.datasets import Dataset, list_datasets, load_dataset
from cri.modeling import risk_band
from cri.settings import Settings

STAGES = ("ingest", "split", "analysis", "models", "evaluation", "explain", "monitoring", "robustness")
BANDS = ("Low", "Moderate", "High", "Very high")
BAND_RANGE = {"Low": "under 10%", "Moderate": "10% to 20%", "High": "20% to 40%", "Very high": "40% or more"}
HELD_OUT = ("calibration", "threshold", "test")
MODEL_NAMES = {
    "lightgbm": ("Gradient-boosted model", "LightGBM"),
    "logistic": ("Regression model", "Logistic regression"),
    "scorecard": ("Points scorecard", "WoE scorecard"),
}

# Saved results the interface may read directly, by stage folder.
READABLE = {
    "dq": {"findings", "column_profile", "code_values", "load_reconciliation"},
    "split": {"partition_summary", "fold_summary"},
    "features": {"feature_catalog"},
    "eda": {"portfolio_kpis", "segment_rates"},
    "analysis": {"factors", "factor_bins", "correlations", "distributions", "outliers", "portfolio_amounts"},
    "models": {"cv_summary", "cv_folds", "calibration_choice", "partition_metrics", "threshold_curve",
               "threshold_check", "scorecard_points", "scorecard_selection", "logistic_coefficients",
               "lightgbm_gain"},
    "evaluation": {"test_metrics", "risk_bands", "paired_differences", "curves", "reliability"},
    "explain": {"importance"},
    "monitoring": {"psi_partitions", "monthly_behaviour", "stress", "performance", "factor_shocks", "warnings"},
    "robustness": {"fairness", "comparison", "checks"},
}


def records(frame: pd.DataFrame | None) -> list[dict]:
    if frame is None:
        return []
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def clean(v):
    """A JSON-safe scalar (NaN and infinities become null)."""
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if math.isnan(v) or math.isinf(v) else float(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    return v


class DatasetView:
    """One dataset's saved results, with the labels needed to describe them."""

    def __init__(self, settings: Settings, key: str):
        self.settings = settings
        self.ds: Dataset = load_dataset(settings, key)
        self.base: Path = settings.dataset_artefacts(self.ds.key)
        self.manifest = artefacts.read_manifest(self.base)
        self._cache: dict[str, pd.DataFrame | None] = {}

    # -- reading ---------------------------------------------------------------------
    def stage_ready(self, stage: str) -> bool:
        rec = self.manifest.get("stages", {}).get(stage)
        return bool(rec) and rec.get("status", "succeeded") == "succeeded"

    def frame(self, relative: str) -> pd.DataFrame | None:
        if relative not in self._cache:
            path = self.base / relative
            self._cache[relative] = pd.read_parquet(path) if path.is_file() else None
        return self._cache[relative]

    def frozen(self) -> dict | None:
        path = self.base / "models" / "frozen.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def label(self, feature: str) -> str:
        return self.ds.label_of(feature)

    def findings(self) -> pd.DataFrame | None:
        """Data-quality findings as shown to users. Undocumented codes that the dataset specification
        already lists, with a recorded treatment, are known and handled: they are shown as notes,
        not warnings. Anything the specification does not expect keeps its severity."""
        dq = self.frame("dq/findings.parquet")
        if dq is None:
            return None
        known = (dq["check_id"] == "codes.undocumented") & (dq["severity"] == "warning") & \
            dq["treatment"].fillna("").astype(str).str.len().gt(0)
        dq = dq.copy()
        dq.loc[known, "severity"] = "info"
        dq.loc[known, "title"] = "Known undocumented codes (handled)"
        return dq

    def with_missing_wording(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Replace the generic "Not recorded" group with what an empty value means for that feature
        (for example "No serious delay in 6 months"), where the dataset says so."""
        from cri.binning import MISSING

        words = self.ds.meta.get("missing_labels") or {}
        cols = [c for c in ("bin", "highest_bin", "lowest_bin", "level") if c in frame.columns]
        if not words or "feature" not in frame.columns or not cols:
            return frame
        frame = frame.copy()
        for c in cols:
            hit = (frame[c].astype(str) == MISSING) & frame["feature"].isin(list(words))
            if hit.any():
                frame.loc[hit, c] = frame.loc[hit, "feature"].map(words)
        return frame

    def level_names(self) -> dict[str, str]:
        from cri.analysis import level_names
        try:
            return level_names(self.ds)
        except Exception:  # noqa: BLE001 - names are cosmetic
            return {}

    # -- summaries -------------------------------------------------------------------
    def summary(self) -> dict:
        stages = self.manifest.get("stages", {})
        frozen = self.frozen()
        ingest = stages.get("ingest") or {}
        done = [s for s in STAGES if self.stage_ready(s)]
        return {
            "key": self.ds.key, "name": self.ds.name, "kind": self.ds.kind,
            "entity": self.ds.entity_label, "entity_plural": self.ds.entity_plural,
            "outcome": self.ds.outcome_label, "currency": self.ds.currency,
            "description": self.ds.meta.get("population", ""), "source_file": self.ds.meta.get("source_file", ""),
            "source_kind": ingest.get("source_kind"), "rows": ingest.get("rows"),
            "stages": {s: {"ready": self.stage_ready(s), "updated_at": (stages.get(s) or {}).get("updated_at")}
                       for s in STAGES},
            "stages_done": len(done), "stages_total": len(STAGES),
            "ready": all(self.stage_ready(s) for s in STAGES),
            "business_fields": self.ds.business,
            "model": None if not frozen else {
                "primary": frozen.get("primary_model"),
                "primary_name": MODEL_NAMES.get(frozen.get("primary_model"), (frozen.get("primary_model"),) * 2),
                "risk_limit": frozen.get("risk_limit"), "sha256": frozen.get("bundle_sha256"),
                "run_id": frozen.get("run_id"), "loss": (frozen.get("settings") or {}).get("loss"),
                "margin": (frozen.get("settings") or {}).get("margin"),
                "features": len(frozen.get("features") or [])},
        }

    def scores(self) -> pd.DataFrame | None:
        return self.frame("explain/scores.parquet")

    def portfolio(self) -> dict:
        kpis = self.frame("eda/portfolio_kpis.parquet")
        k = records(kpis)[0] if kpis is not None and len(kpis) else None
        s = self.scores()
        out: dict = {"observed": k, "scored": None, "bands": [], "band_check": [], "attention": [],
                     "drivers": [], "test_auc": None, "pd_hist": []}
        if s is not None:
            held = s[s["partition"].isin(HELD_OUT)]
            limit = (self.frozen() or {}).get("risk_limit")

            def block(frame: pd.DataFrame) -> dict:
                bal = frame["balance"] if "balance" in frame else None
                return {
                    "accounts": int(len(frame)),
                    "expected_defaults": clean(frame["pd"].sum()),
                    "expected_default_rate": clean(frame["pd"].mean()),
                    "flagged": int(frame["flagged"].sum()),
                    "flagged_share": clean(frame["flagged"].mean()),
                    "exposure": clean(frame["exposure"].sum()) if "exposure" in frame else None,
                    "limit_at_risk": clean(frame["amount_at_risk"].sum()) if "amount_at_risk" in frame else None,
                    "balance_at_risk": clean((frame["pd"] * pd.to_numeric(bal, errors="coerce")).sum())
                    if bal is not None and pd.to_numeric(bal, errors="coerce").notna().any() else None,
                }
            out["scored"] = {"all": block(s), "held_out": block(held), "risk_limit": limit,
                             "held_out_partitions": list(HELD_OUT)}
            for band in BANDS:
                a, h = s[s["risk_band"] == band], held[held["risk_band"] == band]
                out["bands"].append({"band": band, "range": BAND_RANGE[band], "accounts": int(len(a)),
                                     "share": clean(len(a) / len(s)) if len(s) else None,
                                     "held_out_accounts": int(len(h)),
                                     "held_out_share": clean(len(h) / len(held)) if len(held) else None,
                                     "exposure": clean(a["exposure"].sum()) if "exposure" in a else None,
                                     "mean_pd": clean(a["pd"].mean()) if len(a) else None})
            edges = np.linspace(0, 1, 21)
            counts, _ = np.histogram(s["pd"].clip(0, 1), bins=edges)
            out["pd_hist"] = [{"from": round(float(lo), 4), "to": round(float(hi), 4), "accounts": int(n),
                               "band": str(risk_band(np.array([(lo + hi) / 2]))[0])}
                              for lo, hi, n in zip(edges[:-1], edges[1:], counts)]
        checks = self.frame("robustness/checks.parquet")
        out["trust"] = None if checks is None else {
            "checks": int(len(checks)), "passed": int((checks["severity"] == "pass").sum()),
            "warnings": int((checks["severity"] == "warning").sum())}
        bands = self.frame("evaluation/risk_bands.parquet")
        frozen = self.frozen()
        if bands is not None and frozen:
            out["band_check"] = records(bands[bands["model"] == frozen["primary_model"]])
        metrics = self.frame("evaluation/test_metrics.parquet")
        if metrics is not None and frozen:
            m = metrics[(metrics["model"] == frozen["primary_model"]) & (metrics["metric"] == "roc_auc")]
            out["test_auc"] = records(m)[0] if len(m) else None
        segs = self.frame("eda/segment_rates.parquet")
        if segs is not None and k is not None:
            avg = k["default_rate"]
            hot = segs[(segs["ci_low"] > avg) & (segs["share_of_accounts"] >= 0.02)]
            hot = hot.sort_values("default_rate", ascending=False).head(6)
            out["attention"] = records(hot[["segment", "segment_title", "level", "accounts", "share_of_accounts",
                                            "default_rate", "ci_low", "ci_high"]])
        factors = self.frame("analysis/factors.parquet")
        if factors is not None:
            top = factors.sort_values("rank").head(5)
            out["drivers"] = [{"feature": r.feature, "label": r.label, "strength": r.strength,
                               "direction": r.direction} for r in top.itertuples()]
        return out

    # -- customers -------------------------------------------------------------------
    def _reason_label(self, feature) -> str | None:
        return None if feature is None or (isinstance(feature, float) and math.isnan(feature)) \
            else self.label(str(feature))

    def _top_drivers(self, ids, n: int = 3) -> dict:
        """The factors that raise each customer's predicted risk most (primary model contributions),
        the same reasons the customer page shows."""
        contrib = self.frame("explain/contributions.parquet")
        if contrib is None:
            return {}
        sub = contrib[contrib["entity_id"].isin(list(ids))].set_index("entity_id")
        sub = sub.drop(columns=[c for c in ("baseline",) if c in sub.columns])
        values = sub.to_numpy(dtype=float)
        order = np.argsort(-np.nan_to_num(values, nan=-np.inf), axis=1)[:, :n]
        labels = np.array([self.label(str(c)) for c in sub.columns], dtype=object)
        fv = self.frame("explain/feature_values.parquet")
        fv = fv.set_index("entity_id") if fv is not None else None
        names = self.level_names() if fv is not None else {}
        out = {}
        for eid, idx, vals in zip(sub.index, order, values):
            reasons = []
            for j in idx:
                if vals[j] <= 0:
                    continue
                col = sub.columns[j]
                if fv is not None and eid in fv.index and col in fv.columns:
                    reasons.append(f"{labels[j]}: {self.value_text(col, fv.at[eid, col], names)}")
                else:
                    reasons.append(labels[j])
            out[eid] = reasons
        return out

    _SHARE_HINTS = ("ratio", "utilisation", "_rel_", "paid_to_")

    def value_text(self, feature: str, v, names: dict | None = None) -> str:
        """A feature value in words: level names, the dataset's wording for empty values, shares as %."""
        v = clean(v)
        if v is None:
            return (self.ds.meta.get("missing_labels") or {}).get(feature, "not recorded")
        if isinstance(v, str):
            return (names or {}).get(v, v)
        if isinstance(v, bool):
            return "yes" if v else "no"
        if any(h in feature for h in self._SHARE_HINTS):
            return f"{v * 100:.0f}%"
        if feature == self.ds.business.get("exposure") or feature == "credit_limit":
            return f"{self.ds.currency} {v:,.0f}".strip()
        if feature.startswith("months_since") and v == 0:
            return "0 (this month)"
        return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"

    def watchlist(self, *, band: str | None = None, flagged: bool | None = None, q: str | None = None,
                  partition: str | None = None, sort: str = "pd", desc: bool = True, offset: int = 0,
                  limit: int = 50, top: int | None = None) -> dict:
        """Customers ranked for review. `top` keeps only the N highest chances of default (a review
        queue sized to the team's capacity); other filters apply within it."""
        s = self.scores()
        if s is None:
            return {"total": 0, "rows": []}
        frame = s.sort_values(["pd", "entity_id"], ascending=[False, True]).head(top) if top else s
        if band:
            frame = frame[frame["risk_band"] == band]
        if flagged is not None:
            frame = frame[frame["flagged"] == flagged]
        if partition == "held_out":
            frame = frame[frame["partition"].isin(HELD_OUT)]
        if q:
            frame = frame[frame["entity_id"].astype(str).str.contains(q.strip(), regex=False)]
        sort = sort if sort in frame.columns else "pd"
        frame = frame.sort_values(sort, ascending=not desc, na_position="last")
        total = len(frame)
        page = frame.iloc[offset:offset + limit]
        top = self._top_drivers(page["entity_id"])
        rows = []
        for r in page.to_dict(orient="records"):
            rows.append({
                "id": clean(r["entity_id"]), "pd": clean(r["pd"]), "band": r["risk_band"],
                "flagged": bool(r["flagged"]), "partition": r["partition"],
                "exposure": clean(r.get("exposure")), "balance": clean(pd.to_numeric(r.get("balance"), errors="coerce")),
                "amount_at_risk": clean(r.get("amount_at_risk")),
                "reasons": top.get(r["entity_id"], []),
            })
        return {"total": total, "rows": rows}

    def customer(self, entity_id: int) -> dict | None:
        s = self.scores()
        if s is None:
            return None
        row = s[s["entity_id"] == entity_id]
        if row.empty:
            return None
        r = row.iloc[0]
        names = self.level_names()
        out = {"id": int(entity_id), "pd": clean(r["pd"]), "band": r["risk_band"], "flagged": bool(r["flagged"]),
               "partition": r["partition"],
               "models": {m: clean(r.get(f"pd_{m}")) for m in MODEL_NAMES if f"pd_{m}" in row},
               "exposure": clean(r.get("exposure")),
               "balance": clean(pd.to_numeric(r.get("balance"), errors="coerce")),
               "age": clean(pd.to_numeric(r.get("age"), errors="coerce")) if "age" in row else None,
               "amount_at_risk": clean(r.get("amount_at_risk")), "risk_limit": (self.frozen() or {}).get("risk_limit"),
               "factors": [], "reasons": [], "score": None}
        values = self.frame("explain/feature_values.parquet")
        contrib = self.frame("explain/contributions.parquet")
        vrow = values[values["entity_id"] == entity_id].iloc[0] if values is not None else None
        crow = contrib[contrib["entity_id"] == entity_id].iloc[0] if contrib is not None else None
        feats = [f.name for f in self.ds.features if vrow is None or f.name in vrow.index]
        for f in feats:
            v = clean(vrow[f]) if vrow is not None and f in vrow.index else None
            shown = names.get(str(v), v) if isinstance(v, str) else v
            if v is None:
                shown = (self.ds.meta.get("missing_labels") or {}).get(f, "Not recorded")
            c = clean(crow[f]) if crow is not None and f in crow.index else None
            out["factors"].append({"feature": f, "label": self.label(f), "value": shown, "raw": v,
                                   "contribution": c})
        out["factors"].sort(key=lambda x: -(x["contribution"] or 0))
        if crow is not None and "baseline" in crow.index:
            out["baseline"] = clean(crow["baseline"])
        reasons = self.frame("explain/reasons.parquet")
        if reasons is not None:
            rr = reasons[reasons["entity_id"] == entity_id]
            if len(rr):
                x = rr.iloc[0]
                out["reasons"] = [{"feature": x[f"reason_{i}"], "label": self.label(str(x[f"reason_{i}"])),
                                   "points_lost": clean(x[f"reason_{i}_points_lost"])}
                                  for i in (1, 2, 3) if isinstance(x[f"reason_{i}"], str)]
        points = self.frame("explain/scorecard_points.parquet")
        if points is not None:
            pr = points[points["entity_id"] == entity_id]
            if len(pr):
                p = pr.iloc[0]
                out["score"] = {"total": clean(p["total_score"]),
                                "parts": [{"feature": c, "label": self.label(c), "points": clean(p[c])}
                                          for c in pr.columns if c not in ("entity_id", "total_score")]}
        return out

    # -- risk limit ------------------------------------------------------------------
    def simulate(self, limit: float) -> dict:
        s = self.scores()
        frozen = self.frozen() or {}
        if s is None:
            return {}
        flagged = s[s["pd"] >= limit]
        held = s[s["partition"].isin(HELD_OUT)]
        out = {
            "limit": limit, "frozen_limit": frozen.get("risk_limit"),
            "accounts": int(len(s)), "flagged": int(len(flagged)), "flagged_share": clean(len(flagged) / len(s)),
            "expected_defaults_flagged": clean(flagged["pd"].sum()),
            "expected_defaults_total": clean(s["pd"].sum()),
            "exposure_flagged": clean(flagged["exposure"].sum()) if "exposure" in s else None,
            "held_out_flagged_share": clean((held["pd"] >= limit).mean()) if len(held) else None,
            "observed": None,
        }
        curve = self.frame("models/threshold_curve.parquet")
        if curve is not None and frozen.get("primary_model"):
            c = curve[curve["model"] == frozen["primary_model"]].copy()
            if len(c):
                c["gap"] = (c["limit"] - limit).abs()
                best = c.sort_values("gap").iloc[0]
                out["observed"] = {k: clean(best[k]) for k in ("limit", "flagged_share", "defaults_caught_share",
                                                               "default_rate_not_flagged", "cost_per_1000",
                                                               "missed_defaults", "good_flagged")}
        return out

    def curve(self) -> list[dict]:
        curve = self.frame("models/threshold_curve.parquet")
        frozen = self.frozen() or {}
        if curve is None:
            return []
        return records(curve[curve["model"] == frozen.get("primary_model")])

    # -- alerts ----------------------------------------------------------------------
    def alerts(self) -> list[dict]:
        out = []
        w = self.frame("monitoring/warnings.parquet")
        if w is not None:   # the data-health count is recomputed below from the findings as shown
            w = w[w["area"] != "Data health"]
        for r in records(w):
            out.append({**r, "source": "Monitoring"})
        psi = self.frame("monitoring/psi_partitions.parquet")
        if psi is not None:
            moved = psi[psi["status"] != "Stable"]
            for r in moved.sort_values("psi", ascending=False).head(5).itertuples():
                out.append({"severity": "warning" if r.psi >= 0.25 else "info", "area": "Customer changes",
                            "title": f"{r.label} has shifted",
                            "detail": f"Distribution changed between groups (stability index {r.psi:.2f})",
                            "action": "Check whether recent customers differ from the ones the model learned from",
                            "source": "Monitoring"})
        dq = self.findings()
        if dq is not None:
            bad = dq[dq["severity"].isin(["error", "warning"])]
            for title, g in bad.groupby("title", sort=False):
                cols = [c for c in g["column"].dropna().astype(str) if c]
                first = g.iloc[0]
                detail = (f"Columns: {', '.join(cols[:6])}{' and more' if len(cols) > 6 else ''}" if len(cols) > 1
                          else (first["detail"] or (f"Column: {cols[0]}" if cols else "")))
                out.append({"severity": "error" if (g["severity"] == "error").any() else "warning",
                            "area": "Data health", "title": title, "detail": detail,
                            "action": first["treatment"] or "", "source": "Data checks"})
        seen, unique = set(), []
        for a in out:
            k = (a["title"], a.get("detail"))
            if k not in seen:
                seen.add(k)
                unique.append(a)
        return unique


def list_all(settings: Settings) -> list[dict]:
    out = []
    for d in list_datasets(settings):
        try:
            out.append(DatasetView(settings, d["key"]).summary())
        except Exception as exc:  # noqa: BLE001 - a damaged upload must not hide the others
            out.append({"key": d["key"], "name": d["name"], "kind": d["kind"], "error": str(exc)})
    return out
