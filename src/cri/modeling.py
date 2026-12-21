"""Risk models: Logistic Regression, a WoE points scorecard and LightGBM.

Order of work (Blueprint v3, unchanged):
1. Preprocessing is learned on Train only (clipping limits, medians, category levels).
2. Each model's settings are chosen by 5-fold cross-validation inside Train, using the
   fold numbers stored with the split.
3. Final models are refitted on all of Train.
4. A calibrator (none, Platt or isotonic) is chosen on the Calibration partition by
   cross-validated Brier score, preferring the simplest within 1% of the best.
5. The risk limit t* = P / (P + L) is checked on the Threshold-validation partition.
6. The primary model is the one with the best Train cross-validation ROC-AUC. Test is
   never read here; that happens once, in cri.evaluation, after this bundle is frozen.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import uuid
from dataclasses import dataclass, field

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold

from cri import artefacts
from cri.binning import MISSING, Binner, bin_table, fit_binner
from cri.datasets import Dataset
from cri.db import apply_migrations, connect
from cri.errors import ArtefactMissingError, DataValidationError
from cri.logging_setup import get_logger
from cri.partitions import load_labelled
from cri.settings import DatabaseSettings, Settings

log = get_logger("models")

MODELS = ("logistic", "scorecard", "lightgbm")
MODEL_LABELS = {"logistic": "Logistic Regression", "scorecard": "WoE scorecard", "lightgbm": "LightGBM"}
MODEL_BUSINESS = {"logistic": "Statistical model", "scorecard": "Points scorecard",
                  "lightgbm": "Machine-learning model"}
LR_GRID = (0.01, 0.1, 1.0)
LGB_PARAMS = {"objective": "binary", "learning_rate": 0.05, "num_leaves": 15, "min_child_samples": 100,
              "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0,
              "seed": 42, "deterministic": True, "force_col_wise": True, "num_threads": 1, "verbose": -1}
# Illustrative cost assumptions (Decision D27): a missed default costs L, a good customer
# sent to review or declined costs P (forgone margin). Users change them in the simulator.
DEFAULT_LOSS, DEFAULT_MARGIN = 5.0, 1.0
RISK_BANDS = ((0.10, "Low"), (0.20, "Moderate"), (0.40, "High"), (1.01, "Very high"))
SCORE_POINTS, SCORE_ODDS, SCORE_PDO = 600.0, 50.0, 20.0


def risk_band(pd_: np.ndarray | pd.Series) -> np.ndarray:
    p = np.asarray(pd_, dtype=float)
    out = np.empty(len(p), dtype=object)
    lower = 0.0
    for upper, name in RISK_BANDS:
        out[(p >= lower) & (p < upper)] = name
        lower = upper
    return out


def band_edges() -> list[tuple[str, float, float]]:
    lower, out = 0.0, []
    for upper, name in RISK_BANDS:
        out.append((name, lower, min(upper, 1.0)))
        lower = upper
    return out


# --------------------------------------------------------------------------------
# preprocessing (fitted on Train)

@dataclass
class Preprocessor:
    numeric: list[str]
    category: list[str]
    clip: dict[str, tuple[float, float]] = field(default_factory=dict)
    median: dict[str, float] = field(default_factory=dict)
    mean: dict[str, float] = field(default_factory=dict)
    std: dict[str, float] = field(default_factory=dict)
    missing_flag: list[str] = field(default_factory=list)
    levels: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def fit(cls, frame: pd.DataFrame, ds: Dataset, features: list[str]) -> "Preprocessor":
        num = [f for f in features if ds.feature(f).kind == "numeric"]
        cat = [f for f in features if ds.feature(f).kind == "category"]
        p = cls(num, cat)
        for f in num:
            x = pd.to_numeric(frame[f], errors="coerce").astype(float)
            lo, hi = (np.nanquantile(x, [0.005, 0.995]) if x.notna().any() else (0.0, 0.0))
            p.clip[f] = (float(lo), float(hi))
            med = float(np.nanmedian(x)) if x.notna().any() else 0.0
            p.median[f] = med
            z = x.clip(lo, hi).fillna(med)
            p.mean[f] = float(z.mean())
            p.std[f] = float(z.std()) or 1.0
            if x.isna().any():
                p.missing_flag.append(f)
        for f in cat:
            shares = frame[f].astype("string").fillna(MISSING).value_counts(normalize=True)
            p.levels[f] = sorted(str(v) for v in shares[shares >= 0.01].index)
        return p

    def _cat(self, frame: pd.DataFrame, f: str) -> pd.Series:
        s = frame[f].astype("string").fillna(MISSING)
        return s.where(s.isin(self.levels[f]), "Other").astype(str)

    def linear(self, frame: pd.DataFrame) -> pd.DataFrame:
        cols = {}
        for f in self.numeric:
            x = pd.to_numeric(frame[f], errors="coerce").astype(float)
            lo, hi = self.clip[f]
            cols[f] = ((x.clip(lo, hi).fillna(self.median[f]) - self.mean[f]) / self.std[f]).to_numpy()
        for f in self.missing_flag:
            cols[f"{f}__missing"] = pd.to_numeric(frame[f], errors="coerce").isna().astype(float).to_numpy()
        for f in self.category:
            s = self._cat(frame, f)
            for level in self.levels[f] + ["Other"]:
                cols[f"{f}={level}"] = (s == level).astype(float).to_numpy()
        return pd.DataFrame(cols, index=frame.index)

    def tree(self, frame: pd.DataFrame) -> pd.DataFrame:
        cols = {}
        for f in self.numeric:
            cols[f] = pd.to_numeric(frame[f], errors="coerce").astype(float).to_numpy()
        for f in self.category:
            cols[f] = pd.Categorical(self._cat(frame, f), categories=self.levels[f] + ["Other"])
        return pd.DataFrame(cols, index=frame.index)


# --------------------------------------------------------------------------------
# scorecard

@dataclass
class Scorecard:
    binners: dict[str, Binner]
    woe: dict[str, dict[str, float]]
    iv: dict[str, float]
    features: list[str]
    model: LogisticRegression | None = None
    dropped: dict[str, str] = field(default_factory=dict)

    @classmethod
    def fit(cls, frame: pd.DataFrame, y: pd.Series, ds: Dataset, features: list[str], *, max_features: int = 15,
            min_iv: float = 0.02) -> "Scorecard":
        binners, woe, iv = {}, {}, {}
        for f in features:
            b = fit_binner(f, ds.feature(f).kind, frame[f], max_bins=8, min_share=0.05)
            labels = pd.Series(b.transform(frame[f]), index=frame.index)
            tab = bin_table(labels, y)
            binners[f] = b
            woe[f] = dict(zip(tab["bin"].astype(str), tab["woe"]))
            iv[f] = float(tab["iv_part"].sum())
        ranked = sorted((f for f in features if iv[f] >= min_iv), key=lambda f: -iv[f])
        sc = cls(binners, woe, iv, ranked[:max_features])
        sc.dropped = {f: "information value below 0.02" for f in features if iv[f] < min_iv}
        sc.dropped.update({f: "outside the 15 strongest characteristics" for f in ranked[max_features:]})
        # Refit until every coefficient has the expected sign (risk falls as WoE rises).
        while sc.features:
            X = sc.woe_matrix(frame)
            m = LogisticRegression(alpha=1.0, max_iter=5000).fit(X, y)
            wrong = [f for f, b in zip(sc.features, m.coef_[0]) if b >= 0]
            if not wrong:
                sc.model = m
                break
            for f in wrong:
                sc.dropped[f] = "unexpected sign when combined with stronger characteristics"
            sc.features = [f for f in sc.features if f not in wrong]
        if sc.model is None:
            raise DataValidationError("No characteristic is strong enough to build a scorecard")
        return sc

    def woe_matrix(self, frame: pd.DataFrame) -> np.ndarray:
        cols = []
        for f in self.features:
            labels = pd.Series(self.binners[f].transform(frame[f]), index=frame.index).astype(str)
            cols.append(labels.map(self.woe[f]).fillna(0.0).to_numpy())
        return np.column_stack(cols)

    def predict(self, frame: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(self.woe_matrix(frame))[:, 1]

    # points: 600 at good:bad 50:1, 20 points to double the odds
    @property
    def factor(self) -> float:
        return SCORE_PDO / math.log(2)

    @property
    def offset(self) -> float:
        return SCORE_POINTS - self.factor * math.log(SCORE_ODDS)

    def points_table(self) -> pd.DataFrame:
        n = len(self.features)
        b0 = float(self.model.intercept_[0])
        rows = []
        for f, beta in zip(self.features, self.model.coef_[0]):
            labels = self.binners[f].labels() + [MISSING]
            for order, label in enumerate(labels):
                if label not in self.woe[f]:
                    continue
                w = self.woe[f][label]
                pts = -(beta * w + b0 / n) * self.factor + self.offset / n
                rows.append({"feature": f, "bin": label, "order": order, "woe": w, "coefficient": float(beta),
                             "points": float(pts)})
        return pd.DataFrame(rows)

    def points(self, frame: pd.DataFrame) -> pd.DataFrame:
        table = self.points_table()
        out = {}
        for f in self.features:
            labels = pd.Series(self.binners[f].transform(frame[f]), index=frame.index).astype(str)
            mp = dict(zip(table.loc[table["feature"] == f, "bin"], table.loc[table["feature"] == f, "points"]))
            # an unseen bin gets the neutral points of a zero WoE
            neutral = -(float(self.model.intercept_[0]) / len(self.features)) * self.factor + \
                self.offset / len(self.features)
            out[f] = labels.map(mp).fillna(neutral).to_numpy()
        return pd.DataFrame(out, index=frame.index)


# --------------------------------------------------------------------------------
# calibration

@dataclass
class Calibrator:
    method: str                    # identity | platt | isotonic
    model: object | None = None

    def apply(self, p: np.ndarray) -> np.ndarray:
        p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
        if self.method == "identity":
            return p
        if self.method == "platt":
            return self.model.predict_proba(np.log(p / (1 - p)).reshape(-1, 1))[:, 1]
        return np.clip(self.model.predict(p), 1e-6, 1 - 1e-6)


def _fit_calibrator(method: str, p: np.ndarray, y: np.ndarray) -> Calibrator:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    if method == "identity":
        return Calibrator("identity")
    if method == "platt":
        return Calibrator("platt", LogisticRegression(alpha=1e-6, max_iter=1000).fit(np.log(p / (1 - p)).reshape(-1, 1), y))
    return Calibrator("isotonic", IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(p, y))


def choose_calibrator(p: np.ndarray, y: np.ndarray, seed: int = 42) -> tuple[Calibrator, pd.DataFrame]:
    """Cross-validated Brier score inside the Calibration partition; simplest within 1% wins."""
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    rows = []
    for method in ("identity", "platt", "isotonic"):
        pred = np.empty(len(p))
        for tr, te in skf.split(p.reshape(-1, 1), y):
            pred[te] = _fit_calibrator(method, p[tr], y[tr]).apply(p[te])
        rows.append({"method": method, "brier_cv": float(brier_score_loss(y, pred)),
                     "log_loss_cv": float(log_loss(y, np.clip(pred, 1e-6, 1 - 1e-6)))})
    table = pd.DataFrame(rows)
    best = table["brier_cv"].min()
    chosen = table[table["brier_cv"] <= best * 1.01].iloc[0]["method"]
    table["chosen"] = table["method"] == chosen
    return _fit_calibrator(chosen, p, y), table


# --------------------------------------------------------------------------------
# metrics

def expected_cost(p: np.ndarray, y: np.ndarray, limit: float, loss: float = DEFAULT_LOSS,
                  margin: float = DEFAULT_MARGIN) -> dict:
    flagged = p >= limit
    missed = int(((~flagged) & (y == 1)).sum())
    false_flags = int((flagged & (y == 0)).sum())
    n = len(y)
    return {"flagged_share": float(flagged.mean()), "missed_defaults": missed, "good_flagged": false_flags,
            "defaults_caught_share": float((flagged & (y == 1)).sum() / max((y == 1).sum(), 1)),
            "default_rate_not_flagged": float(y[~flagged].mean()) if (~flagged).any() else math.nan,
            "cost_per_1000": 1000 * (missed * loss + false_flags * margin) / n}


def threshold_curve(p: np.ndarray, y: np.ndarray, loss: float, margin: float,
                    extra: tuple[float, ...] = ()) -> pd.DataFrame:
    """Cost at every 1% limit, plus any extra limits (the frozen limit, so it can be shown exactly)."""
    rows = []
    grid = sorted(set(np.round(np.arange(0.01, 0.991, 0.01), 2).tolist()) | {float(e) for e in extra})
    for t in grid:
        rows.append({"limit": float(t), **expected_cost(p, y, t, loss, margin)})
    return pd.DataFrame(rows)


def basic_metrics(p: np.ndarray, y: np.ndarray) -> dict:
    return {"roc_auc": float(roc_auc_score(y, p)), "brier": float(brier_score_loss(y, p)),
            "log_loss": float(log_loss(y, np.clip(p, 1e-6, 1 - 1e-6))), "mean_pd": float(np.mean(p)),
            "observed_rate": float(np.mean(y))}


# --------------------------------------------------------------------------------
# the bundle

@dataclass
class Bundle:
    dataset_key: str
    features: list[str]
    pre: Preprocessor
    logistic: LogisticRegression
    logistic_columns: list[str]
    scorecard: Scorecard
    lightgbm: lgb.Booster
    calibrators: dict[str, Calibrator]
    primary: str
    risk_limit: float
    settings: dict

    def raw_scores(self, frame: pd.DataFrame) -> dict[str, np.ndarray]:
        X = self.pre.linear(frame).reindex(columns=self.logistic_columns, fill_value=0.0)
        return {"logistic": self.logistic.predict_proba(X.to_numpy())[:, 1],
                "scorecard": self.scorecard.predict(frame),
                "lightgbm": self.lightgbm.predict(self.pre.tree(frame))}

    def predict(self, frame: pd.DataFrame) -> dict[str, np.ndarray]:
        return {m: self.calibrators[m].apply(p) for m, p in self.raw_scores(frame).items()}

    def contributions(self, frame: pd.DataFrame) -> pd.DataFrame:
        """TreeSHAP contributions (log-odds) of the LightGBM model, computed by LightGBM itself."""
        X = self.pre.tree(frame)
        c = self.lightgbm.predict(X, pred_contrib=True)
        out = pd.DataFrame(c, columns=list(X.columns) + ["baseline"], index=frame.index)
        return out[self.features + ["baseline"]]


def _folds(frame: pd.DataFrame) -> list[tuple[np.ndarray, np.ndarray]]:
    fold = frame["cv_fold"].astype(int).to_numpy()
    return [(np.where(fold != k)[0], np.where(fold == k)[0]) for k in sorted(np.unique(fold))]


def train_models(train: pd.DataFrame, ds: Dataset, features: list[str]) -> tuple[dict, pd.DataFrame, dict]:
    """Cross-validate on Train, then refit each model on all of Train."""
    y = train["target"].astype(int).to_numpy()
    folds = _folds(train)
    cv_rows, oof = [], {m: np.empty(len(y)) for m in MODELS}

    # Logistic Regression: choose C by cross-validated log loss
    best_c, best_ll = None, math.inf
    for c in LR_GRID:
        pred = np.empty(len(y))
        for tr, te in folds:
            pre = Preprocessor.fit(train.iloc[tr], ds, features)
            Xtr, Xte = pre.linear(train.iloc[tr]), pre.linear(train.iloc[te])
            Xte = Xte.reindex(columns=Xtr.columns, fill_value=0.0)
            m = LogisticRegression(alpha=1.0 / c, max_iter=5000).fit(Xtr.to_numpy(), y[tr])
            pred[te] = m.predict_proba(Xte.to_numpy())[:, 1]
        ll = log_loss(y, pred)
        if ll < best_ll:
            best_c, best_ll, oof["logistic"] = c, ll, pred

    # Scorecard: binning and WoE learned inside each fold
    for tr, te in folds:
        sc = Scorecard.fit(train.iloc[tr], pd.Series(y[tr], index=train.index[tr]), ds, features)
        oof["scorecard"][te] = sc.predict(train.iloc[te])

    # LightGBM: rounds from the mean cross-validation curve
    pre_all = Preprocessor.fit(train, ds, features)
    data = lgb.Dataset(pre_all.tree(train), label=y, free_raw_data=False)
    cv = lgb.cv(LGB_PARAMS, data, num_boost_round=2000, folds=folds, stratified=False,
                callbacks=[lgb.early_stopping(50, verbose=False)], return_cvbooster=True)
    rounds = len(cv["valid binary_logloss-mean"])
    for k, (tr, te) in enumerate(folds):
        oof["lightgbm"][te] = cv["cvbooster"].boosters[k].predict(pre_all.tree(train.iloc[te]),
                                                                    num_iteration=rounds)
    # Note: LightGBM's per-fold preprocessing only clips nothing and fixes category levels, which
    # come from Train as a whole; numeric inputs are used as they are (trees ignore scale).

    for m in MODELS:
        for k, (_, te) in enumerate(folds):
            cv_rows.append({"model": m, "fold": k + 1, "roc_auc": float(roc_auc_score(y[te], oof[m][te])),
                            "brier": float(brier_score_loss(y[te], oof[m][te]))})
    cv_table = pd.DataFrame(cv_rows)

    # final fits on all of Train
    X = pre_all.linear(train)
    logistic = LogisticRegression(alpha=1.0 / best_c, max_iter=5000).fit(X.to_numpy(), y)
    scorecard = Scorecard.fit(train, pd.Series(y, index=train.index), ds, features)
    booster = lgb.train(LGB_PARAMS, lgb.Dataset(pre_all.tree(train), label=y), num_boost_round=rounds)
    fitted = {"pre": pre_all, "logistic": logistic, "logistic_columns": list(X.columns), "scorecard": scorecard,
              "lightgbm": booster}
    info = {"logistic_C": best_c, "lightgbm_rounds": rounds, "oof": oof}
    return fitted, cv_table, info


def run_models(settings: Settings, db: DatabaseSettings, ds: Dataset, *, loss: float = DEFAULT_LOSS,
               margin: float = DEFAULT_MARGIN, dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(ds.key)
    stages = artefacts.read_manifest(base).get("stages", {})
    split, feats = stages.get("split"), stages.get("features")
    if not split or not feats:
        raise ArtefactMissingError("Models need the split and the feature build. Run the earlier stages.")
    features = [f for f in feats.get("s1", []) if f in {x.name for x in ds.features}]
    if not features:
        raise DataValidationError("No risk factors are available for modelling")
    with connect(db, dbname) as conn:
        apply_migrations(conn, settings.migrations_dir)
        train = load_labelled(conn, ds, split["split_id"], ["train"], purpose="models: fit and cross-validate")
        cal = load_labelled(conn, ds, split["split_id"], ["calibration"], purpose="models: choose calibrator")
        thr = load_labelled(conn, ds, split["split_id"], ["threshold"], purpose="models: verify risk limit")
    for name, part in (("Train", train), ("Calibration", cal), ("Threshold-validation", thr)):
        if part.empty or part["target"].nunique() < 2:
            raise DataValidationError(f"The {name} partition needs both defaults and non-defaults")

    fitted, cv_table, info = train_models(train, ds, features)
    cv_mean = cv_table.groupby("model")[["roc_auc", "brier"]].agg(["mean", "std"])
    primary = max(MODELS, key=lambda m: cv_mean.loc[m, ("roc_auc", "mean")])

    probe = Bundle(ds.key, features, fitted["pre"], fitted["logistic"], fitted["logistic_columns"],
                   fitted["scorecard"], fitted["lightgbm"], {m: Calibrator("identity") for m in MODELS}, primary,
                   0.5, {})
    raw_cal = probe.raw_scores(cal)
    y_cal = cal["target"].astype(int).to_numpy()
    calibrators, cal_rows = {}, []
    for m in MODELS:
        calibrators[m], table = choose_calibrator(raw_cal[m], y_cal)
        cal_rows.append(table.assign(model=m))
    cal_table = pd.concat(cal_rows, ignore_index=True)

    limit = round(margin / (margin + loss), 4)
    probe.calibrators = calibrators
    p_thr = probe.predict(thr)
    y_thr = thr["target"].astype(int).to_numpy()
    curves, checks, part_metrics = [], [], []
    for m in MODELS:
        curve = threshold_curve(p_thr[m], y_thr, loss, margin, extra=(limit,)).assign(model=m)
        curves.append(curve)
        best = curve.loc[curve["cost_per_1000"].idxmin()]
        at = expected_cost(p_thr[m], y_thr, limit, loss, margin)
        checks.append({"model": m, "risk_limit": limit, "cost_at_limit": at["cost_per_1000"],
                       "best_limit_on_partition": float(best["limit"]), "best_cost": float(best["cost_per_1000"]),
                       "flagged_share": at["flagged_share"], "defaults_caught_share": at["defaults_caught_share"]})
        for part_name, p, yy in (("calibration", probe.predict(cal)[m], y_cal), ("threshold", p_thr[m], y_thr)):
            for k, v in basic_metrics(p, yy).items():
                part_metrics.append({"model": m, "partition": part_name, "metric": k, "value": v})
    curve_table = pd.concat(curves, ignore_index=True)
    check_table = pd.DataFrame(checks)

    run_settings = {"loss": loss, "margin": margin, "risk_limit": limit, "logistic_C": info["logistic_C"],
                    "lightgbm_rounds": info["lightgbm_rounds"], "lightgbm_params": LGB_PARAMS,
                    "scorecard_features": fitted["scorecard"].features, "risk_bands": RISK_BANDS,
                    "split_sha256": split["sha256"], "feature_build_id": feats["build_id"]}
    bundle = Bundle(ds.key, features, fitted["pre"], fitted["logistic"], fitted["logistic_columns"],
                    fitted["scorecard"], fitted["lightgbm"], calibrators, primary, limit, run_settings)
    buf = io.BytesIO()
    joblib.dump(bundle, buf)
    blob = buf.getvalue()
    digest = hashlib.sha256(blob).hexdigest()
    run_id = str(uuid.uuid4())

    # outputs
    models_dir = base / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    artefacts.invalidate_after(base, "models")
    (models_dir / "bundle.joblib").write_bytes(blob)
    frozen = {"run_id": run_id, "bundle_sha256": digest, "primary_model": primary, "risk_limit": limit,
              "features": features, "settings": run_settings, "split_id": split["split_id"]}
    (models_dir / "frozen.json").write_text(json.dumps(frozen, indent=2, default=str), encoding="utf-8")
    cv_summary = cv_table.groupby("model").agg(roc_auc_mean=("roc_auc", "mean"), roc_auc_std=("roc_auc", "std"),
                                               brier_mean=("brier", "mean"), brier_std=("brier", "std")).reset_index()
    artefacts.write_frame(base, "models/cv_folds.parquet", cv_table)
    artefacts.write_frame(base, "models/cv_summary.parquet", cv_summary)
    artefacts.write_frame(base, "models/calibration_choice.parquet", cal_table)
    artefacts.write_frame(base, "models/threshold_curve.parquet", curve_table)
    artefacts.write_frame(base, "models/threshold_check.parquet", check_table)
    artefacts.write_frame(base, "models/partition_metrics.parquet", pd.DataFrame(part_metrics))
    coef = pd.DataFrame({"term": fitted["logistic_columns"], "coefficient": fitted["logistic"].coef_[0]})
    coef["feature"] = coef["term"].str.split(r"__missing|=", regex=True).str[0]
    artefacts.write_frame(base, "models/logistic_coefficients.parquet", coef)
    sc = fitted["scorecard"]
    artefacts.write_frame(base, "models/scorecard_points.parquet", sc.points_table())
    artefacts.write_frame(base, "models/scorecard_selection.parquet", pd.DataFrame(
        [{"feature": f, "information_value": sc.iv[f], "used": f in sc.features, "reason": sc.dropped.get(f, "")}
         for f in features]))
    gain = fitted["lightgbm"].feature_importance("gain")
    artefacts.write_frame(base, "models/lightgbm_gain.parquet",
                          pd.DataFrame({"feature": fitted["lightgbm"].feature_name(),
                                        "gain": gain / max(gain.sum(), 1e-12)}))

    with connect(db, dbname) as conn:
        with conn.transaction():
            conn.execute(
                "INSERT INTO meta.model_runs (run_id, dataset_key, split_id, feature_columns, settings, primary_model, "
                "risk_limit, frozen_sha256) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (run_id, ds.key, split["split_id"], json.dumps(features), json.dumps(run_settings, default=str),
                 primary, limit, digest))
            rows = [(run_id, r.model, "train_cv", f"{k}", float(getattr(r, f"{k}_mean")), None, None)
                    for r in cv_summary.itertuples() for k in ("roc_auc", "brier")]
            rows += [(run_id, r["model"], r["partition"], r["metric"], r["value"], None, None) for r in part_metrics]
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO meta.model_metrics (run_id, model, partition, metric, value, ci_low, "
                                "ci_high) VALUES (%s, %s, %s, %s, %s, %s, %s)", rows)
    artefacts.update_manifest(base, "models", {
        "run_id": run_id, "bundle_sha256": digest, "primary_model": primary, "risk_limit": limit,
        "loss": loss, "margin": margin, "features": len(features), "split_id": split["split_id"],
        "split_sha256": split["sha256"], "logistic_C": info["logistic_C"], "lightgbm_rounds": info["lightgbm_rounds"],
        "scorecard_features": len(sc.features), "source_kind": split.get("source_kind"),
        "partitions_read": ["train", "calibration", "threshold"]})
    log.info("Models trained and frozen", extra={"ctx": {"dataset": ds.key, "run_id": run_id, "primary": primary}})
    return {"run_id": run_id, "primary": primary, "cv": cv_summary, "risk_limit": limit, "sha256": digest}


def load_bundle(settings: Settings, ds: Dataset) -> tuple[Bundle, dict]:
    base = settings.dataset_artefacts(ds.key)
    path = base / "models" / "bundle.joblib"
    frozen_path = base / "models" / "frozen.json"
    if not path.is_file() or not frozen_path.is_file():
        raise ArtefactMissingError("No trained models. Run: python -m cri models")
    blob = path.read_bytes()
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    if hashlib.sha256(blob).hexdigest() != frozen["bundle_sha256"]:
        raise DataValidationError("The saved models differ from the frozen record. Retrain with: python -m cri models")
    return joblib.load(io.BytesIO(blob)), frozen
