"""Phase 5: fairness audit and robustness checks of the frozen models.

Three questions, each answered without touching the Test partition:

1. Fairness. Do the frozen primary model and its risk limit treat groups of customers
   differently? Groups come from the sensitive attributes, which are never model inputs
   (UCI: sex and age band from the audit view; uploads: columns marked "sensitive", and
   age bands when an age column was mapped). Measured on the Calibration and
   Limit-check partitions, which the models were not trained on.

2. Feature-set comparison. How much do the behaviour features add over the profile-only
   set (S0 vs S1)? Cross-validation on Train with the same folds and the same model
   code, plus a refit-on-Train check on the Calibration partition (ranking only).

3. Payment alignment (assumption A1). The UCI file does not say which bill a payment
   settles. The primary build assumes the previous month's bill. The alternative build
   (same month) is created in separate views, compared the same way, then dropped.

What the numbers are not: the fairness measures describe this model on this data. They
are not a legal finding. Small groups give unstable rates, so groups under
MIN_GROUP rows are reported but not judged.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score

from cri import artefacts
from cri.datasets import Dataset
from cri.db import connect
from cri.logging_setup import get_logger
from cri.modeling import MODELS, load_bundle, train_models
from cri.partitions import load_labelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("robustness")

HELD_OUT = ["calibration", "threshold"]          # never "test"
MIN_GROUP = 100
FOUR_FIFTHS = 0.80
GAP_TPR, GAP_FPR, GAP_CAL = 0.10, 0.05, 0.03
AGE_EDGES = (25, 35, 45, 55, 65)
ALT_SUFFIX = "_a1alt"


# --------------------------------------------------------------------------------
# groups

def _age_band(age: pd.Series) -> pd.Series:
    a = pd.to_numeric(age, errors="coerce")
    labels = [f"under {AGE_EDGES[0]}"] + [f"{lo}-{hi - 1}" for lo, hi in zip(AGE_EDGES, AGE_EDGES[1:])] \
        + [f"{AGE_EDGES[-1]}+"]
    out = pd.cut(a, [-np.inf, *AGE_EDGES, np.inf], right=False, labels=labels).astype(object)
    return out.where(a.notna(), None)


def sensitive_groups(conn, ds: Dataset) -> tuple[pd.DataFrame, dict[str, str]]:
    """entity_id plus one text column per sensitive attribute, and a label for each."""
    from psycopg import sql

    labels: dict[str, str] = {}
    if ds.spec is not None:
        from cri.features import object_names

        cur = conn.execute(f"SELECT * FROM {object_names(ds.spec)['audit']} ORDER BY entity_id")
        frame = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
        out = frame[["entity_id"]].copy()
        for col in ds.sensitive:
            if col == "age":
                continue                         # judged through age_band
            if col in frame:
                codes = ds.spec.column(col).codeset
                names = ds.spec.codesets[codes].all_codes if codes else {}
                out[col] = frame[col].map(lambda v, n=names: n.get(int(v), f"Code {v}") if pd.notna(v) else None)
                labels[col] = col.replace("_", " ").capitalize()
        if "age_band" in frame:
            out["age_band"] = frame["age_band"]
            labels["age_band"] = "Age band"
        return out, labels
    cols = list(ds.sensitive)
    age_col = ds.business.get("age")
    wanted = list(dict.fromkeys(cols + ([age_col] if age_col else [])))
    if not wanted:
        return pd.DataFrame(columns=["entity_id"]), labels
    q = sql.SQL("SELECT entity_id, {} FROM {} ORDER BY entity_id").format(
        sql.SQL(", ").join(sql.Identifier(c) for c in wanted), sql.Identifier("raw", ds.raw_table))
    cur = conn.execute(q)
    frame = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    out = frame[["entity_id"]].copy()
    src = {c["name"]: c.get("label") or c["source"] for c in (ds.config or {}).get("columns", [])}
    for c in cols:
        if c == age_col:
            continue
        s = frame[c]
        if pd.api.types.is_numeric_dtype(s) and s.nunique() > 12:
            continue                             # a continuous attribute needs bands; only age has them
        out[c] = s.map(lambda v: None if pd.isna(v) else str(v))
        labels[c] = src.get(c, c)
    if age_col:
        out["age_band"] = _age_band(frame[age_col])
        labels["age_band"] = "Age band"
    return out, labels


# --------------------------------------------------------------------------------
# fairness

def _group_order(g: str) -> float:
    """Age bands in age order ("under 25" first); other groups keep name order."""
    if g.startswith("under "):
        return -1.0
    head = g.split("-")[0].rstrip("+")
    return float(head) if head.isdigit() else 1e9

def _rate(num, den) -> float:
    return float(num / den) if den else math.nan


def fairness_table(frame: pd.DataFrame, groups: pd.DataFrame, labels: dict[str, str], p: np.ndarray,
                   limit: float) -> pd.DataFrame:
    """One row per (attribute, group)."""
    data = frame[["entity_id", "target"]].copy()
    data["pd"] = p
    data["flagged"] = p >= limit
    data = data.merge(groups, on="entity_id", how="left")
    rows = []
    for attr, label in labels.items():
        for g, d in data.groupby(attr, dropna=True):
            y = d["target"].astype(int).to_numpy()
            pos, neg = int(y.sum()), int(len(y) - y.sum())
            auc = float(roc_auc_score(y, d["pd"])) if pos and neg else math.nan
            rows.append({
                "attribute": attr, "attribute_label": label, "group": str(g), "n": len(d),
                "defaults": pos, "observed_rate": float(y.mean()), "mean_pd": float(d["pd"].mean()),
                "calibration_gap": float(d["pd"].mean() - y.mean()),
                "flagged_share": float(d["flagged"].mean()),
                "defaults_caught": _rate(int((d["flagged"] & (d["target"] == 1)).sum()), pos),
                "good_flagged": _rate(int((d["flagged"] & (d["target"] == 0)).sum()), neg),
                "auc": auc})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["_order"] = out["group"].map(_group_order)
    out = out.sort_values(["attribute", "_order", "group"], kind="stable").drop(columns="_order")
    out = out.reset_index(drop=True)
    judged = []
    for attr, d in out.groupby("attribute", sort=False):
        ref = d.loc[d["n"].idxmax()]
        for idx, r in d.iterrows():
            approve_ratio = _rate(1 - r["flagged_share"], 1 - ref["flagged_share"])
            tpr_gap = r["defaults_caught"] - ref["defaults_caught"]
            fpr_gap = r["good_flagged"] - ref["good_flagged"]
            notes = []
            if r["n"] < MIN_GROUP:
                status = "Too few to judge"
            else:
                if approve_ratio < FOUR_FIFTHS:
                    notes.append(f"not-flagged rate is {approve_ratio:.0%} of the reference group's (below 80%)")
                if abs(fpr_gap) > GAP_FPR:
                    notes.append(f"good customers flagged {fpr_gap:+.1%} vs the reference group")
                if abs(tpr_gap) > GAP_TPR:
                    notes.append(f"defaults caught {tpr_gap:+.1%} vs the reference group")
                if abs(r["calibration_gap"]) > GAP_CAL:
                    notes.append(f"predicted rate {'above' if r['calibration_gap'] > 0 else 'below'} the observed "
                                 f"rate by {abs(r['calibration_gap']):.1%}")
                status = "Review" if notes else "Within guideline"
            judged.append((idx, ref["group"], approve_ratio, tpr_gap, fpr_gap, status, "; ".join(notes)))
    j = pd.DataFrame(judged, columns=["idx", "reference_group", "not_flagged_ratio", "caught_gap",
                                      "good_flagged_gap", "status", "notes"]).set_index("idx")
    return out.join(j)


# --------------------------------------------------------------------------------
# comparisons on Train (cross-validation) and Calibration (refit, ranking only)

def _compare(variant: str, description: str, train: pd.DataFrame, cal: pd.DataFrame, ds: Dataset,
             features: list[str]) -> list[dict]:
    from cri.modeling import Bundle, Calibrator

    fitted, cv, _ = train_models(train, ds, features)
    probe = Bundle(ds.key, features, fitted["pre"], fitted["logistic"], fitted["logistic_columns"],
                   fitted["scorecard"], fitted["lightgbm"], {m: Calibrator("identity") for m in MODELS},
                   MODELS[0], 0.5, {})
    raw = probe.raw_scores(cal)
    y = cal["target"].astype(int).to_numpy()
    rows = []
    for m in MODELS:
        c = cv[cv["model"] == m]
        rows.append({"variant": variant, "description": description, "model": m, "features": len(features),
                     "cv_auc_mean": float(c["roc_auc"].mean()), "cv_auc_sd": float(c["roc_auc"].std()),
                     "cv_brier_mean": float(c["brier"].mean()),
                     "calibration_auc": float(roc_auc_score(y, raw[m])),
                     "calibration_brier_raw": float(brier_score_loss(y, raw[m]))})
    return rows


def _alt_alignment(conn, ds: Dataset) -> tuple[Dataset, object] | None:
    """Build the same-month payment views in a separate name; return (dataset view, spec)."""
    from cri.features import create_feature_objects, object_names

    spec = ds.spec
    if spec is None:
        return None
    current = spec.features.get("payment_settles", "previous_period")
    other = "same_period" if current == "previous_period" else "previous_period"
    alt = dataclasses.replace(spec, features={**spec.features, "payment_settles": other})
    create_feature_objects(conn, alt, ALT_SUFFIX)
    return dataclasses.replace(ds, feature_view=object_names(alt, ALT_SUFFIX)["features"], spec=spec), alt


def _drop_alt(conn, alt) -> None:
    from cri.features import drop_sql

    with conn.transaction():
        for stmt in drop_sql(alt, ALT_SUFFIX):
            conn.execute(stmt)


# --------------------------------------------------------------------------------

def summary_checks(fair: pd.DataFrame, comp: pd.DataFrame, ds: Dataset) -> pd.DataFrame:
    out = []

    def add(severity, area, title, detail):
        out.append({"severity": severity, "area": area, "title": title, "detail": detail})

    if fair.empty:
        add("info", "Fairness", "No sensitive attributes to audit",
            "Mark columns such as sex or age as sensitive when uploading to audit them")
    else:
        rev = fair[fair["status"] == "Review"]
        judged = fair[fair["status"] != "Too few to judge"]
        if judged.empty:
            add("info", "Fairness", "Groups are too small to judge",
                f"Every group has fewer than {MIN_GROUP} held-back {ds.entity_plural}; the rates are shown "
                "but no conclusion is drawn")
        elif rev.empty:
            add("pass", "Fairness", "No group falls outside the guidelines",
                f"{fair['attribute'].nunique()} attribute(s), {len(judged)} groups judged on held-back "
                f"{ds.entity_plural}")
        for r in rev.itertuples():
            add("warning", "Fairness", f"{r.attribute_label}: {r.group} needs review", r.notes)
    if comp.empty:
        add("info", "Feature sets", "Feature-set and payment-alignment checks do not apply",
            "They need a profile-only feature set and monthly payment history, which this dataset does not define")
    else:
        piv = comp.pivot_table(index="model", columns="variant", values="cv_auc_mean")
        if {"S0", "S1"} <= set(piv.columns):
            lift = (piv["S1"] - piv["S0"]).max()
            add("pass" if lift > 0.01 else "warning", "Feature sets",
                f"Repayment behaviour adds up to {lift:+.3f} ROC-AUC over profile data alone",
                "Cross-validated on the analysis sample, same folds and settings")
        if {"S1", "A1"} <= set(piv.columns):
            diff = (piv["A1"] - piv["S1"]).abs().max()
            add("pass" if diff < 0.005 else "warning", "Data assumption",
                f"Payment alignment changes ROC-AUC by at most {diff:.3f}",
                "Results " + ("do not depend" if diff < 0.005 else "depend")
                + " on which bill a payment is assumed to settle")
    return pd.DataFrame(out)


def run_robustness(settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None,
                   comparisons: bool = True) -> dict:
    base = settings.dataset_artefacts(ds.key)
    bundle, frozen = load_bundle(settings, ds)
    stages = artefacts.read_manifest(base).get("stages", {})
    feats = stages.get("features", {})
    with connect(db, dbname) as conn:
        held = load_labelled(conn, ds, frozen["split_id"], HELD_OUT, purpose="robustness: fairness audit")
        groups, labels = sensitive_groups(conn, ds)
        comp_rows: list[dict] = []
        s1 = list(bundle.features)
        s0 = [f for f in feats.get("s0", []) if f in {x.name for x in ds.features}]
        if comparisons and (s0 or ds.spec is not None):
            train = load_labelled(conn, ds, frozen["split_id"], ["train"], purpose="robustness: comparisons")
            cal = held[held["partition"] == "calibration"]
            comp_rows += _compare("S1", "All risk factors (the frozen models' inputs)", train, cal, ds, s1)
            if s0:
                comp_rows += _compare("S0", "Customer profile only (no repayment history)", train, cal, ds, s0)
            built = _alt_alignment(conn, ds)
            if built is not None:
                ds_alt, alt = built
                try:
                    tr_alt = load_labelled(conn, ds_alt, frozen["split_id"], ["train"],
                                           purpose="robustness: payment alignment A1")
                    ca_alt = load_labelled(conn, ds_alt, frozen["split_id"], ["calibration"],
                                           purpose="robustness: payment alignment A1")
                    changed = [f for f in s1 if f in tr_alt and not tr_alt[f].equals(train[f])]
                    comp_rows += [dict(r, changed_features=len(changed)) for r in _compare(
                        "A1", "Payments settle the same month's bill (alternative assumption)",
                        tr_alt, ca_alt, ds, s1)]
                finally:
                    _drop_alt(conn, alt)
    p = bundle.predict(held)[bundle.primary]
    fair = fairness_table(held, groups, labels, p, bundle.risk_limit) if labels else pd.DataFrame()
    comp = pd.DataFrame(comp_rows)
    checks = summary_checks(fair, comp, ds)
    artefacts.invalidate_after(base, "robustness")
    artefacts.write_frame(base, "robustness/fairness.parquet", fair)
    artefacts.write_frame(base, "robustness/comparison.parquet", comp)
    artefacts.write_frame(base, "robustness/checks.parquet", checks)
    artefacts.update_manifest(base, "robustness", {
        "run_id": frozen["run_id"], "primary_model": bundle.primary, "risk_limit": bundle.risk_limit,
        "partitions_read": ["train", *HELD_OUT], "fairness_rows": int(len(held)),
        "attributes": list(labels), "variants": sorted(comp["variant"].unique()) if not comp.empty else [],
        "source_kind": stages.get("split", {}).get("source_kind")})
    log.info("Robustness written", extra={"ctx": {"dataset": ds.key, "groups": len(fair)}})
    return {"fairness": fair, "comparison": comp, "checks": checks}
