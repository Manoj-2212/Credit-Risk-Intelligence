"""Four-way stratified split with CV folds inside Train (Blueprint v3, section 11.1).

Test is drawn first from the full data; Calibration and Threshold-validation are then
drawn from the remainder; what is left is Train, which gets stratified CV folds. The
assignment is stored in meta.split_assignment and exported to CSV; the CSV's SHA-256
identifies the split everywhere downstream.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from dataclasses import dataclass

import numpy as np
import pandas as pd
from psycopg import sql
import sklearn
from sklearn.model_selection import StratifiedKFold, train_test_split

from cri import artefacts
from cri.db import connect
from cri.errors import ArtefactMissingError, DataValidationError
from cri.logging_setup import get_logger
from cri.settings import DatabaseSettings, Settings, SplitSettings
from cri.spec import DatasetSpec

log = get_logger("split")
PARTITIONS = ("train", "calibration", "threshold", "test")


@dataclass(frozen=True)
class SplitResult:
    split_id: str
    sha256: str
    assignment: pd.DataFrame
    summary: pd.DataFrame


def make_split(ids: np.ndarray, target: np.ndarray, cfg: SplitSettings) -> pd.DataFrame:
    """Pure function: assign every id to one partition and Train ids to a CV fold."""
    ids = np.asarray(ids)
    target = np.asarray(target)
    if len(ids) != len(target):
        raise ValueError("ids and target differ in length")
    if len(np.unique(ids)) != len(ids):
        raise DataValidationError("Entity ids must be unique before splitting")
    if set(np.unique(target)) - {0, 1}:
        raise DataValidationError("Target must be 0/1 with no missing values before splitting")

    # Sort first so the result does not depend on the order rows arrive in.
    order = np.argsort(ids, kind="stable")
    ids, target = ids[order], target[order]
    n = len(ids)
    n_test = round(n * cfg.test_share)
    n_cal = round(n * cfg.calibration_share)
    n_thr = round(n * cfg.threshold_share)

    rest_ids, test_ids, rest_y, _ = train_test_split(
        ids, target, test_size=n_test, stratify=target, random_state=cfg.seed)
    train_ids, holdout_ids, train_y, holdout_y = train_test_split(
        rest_ids, rest_y, test_size=n_cal + n_thr, stratify=rest_y, random_state=cfg.seed)
    cal_ids, thr_ids = train_test_split(
        holdout_ids, test_size=n_thr, stratify=holdout_y, random_state=cfg.seed)

    folds = np.empty(len(train_ids), dtype=int)
    skf = StratifiedKFold(n_splits=cfg.cv_folds, shuffle=True, random_state=cfg.seed)
    for fold, (_, hold) in enumerate(skf.split(train_ids, train_y)):
        folds[hold] = fold

    parts = [
        pd.DataFrame({"entity_id": train_ids, "partition": "train", "cv_fold": folds}),
        pd.DataFrame({"entity_id": cal_ids, "partition": "calibration", "cv_fold": pd.NA}),
        pd.DataFrame({"entity_id": thr_ids, "partition": "threshold", "cv_fold": pd.NA}),
        pd.DataFrame({"entity_id": test_ids, "partition": "test", "cv_fold": pd.NA}),
    ]
    out = pd.concat(parts, ignore_index=True)
    out["entity_id"] = out["entity_id"].astype("int64")
    out["cv_fold"] = out["cv_fold"].astype("Int64")
    return out.sort_values("entity_id", kind="stable").reset_index(drop=True)


def assignment_csv(assignment: pd.DataFrame) -> bytes:
    """Canonical CSV (sorted, LF line endings) so the hash is identical on Windows and Linux."""
    buf = io.StringIO()
    assignment.sort_values("entity_id").to_csv(buf, index=False, lineterminator="\n", na_rep="")
    return buf.getvalue().encode("utf-8")


def assignment_hash(assignment: pd.DataFrame) -> str:
    return hashlib.sha256(assignment_csv(assignment)).hexdigest()


def summarise(assignment: pd.DataFrame, target: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    joined = assignment.merge(target.rename("target").reset_index().rename(columns={"index": "entity_id"}),
                              on="entity_id", how="left", validate="one_to_one")
    total = len(joined)
    summary = (joined.groupby("partition").agg(rows=("target", "size"), bads=("target", "sum"))
               .reindex(list(PARTITIONS)).reset_index())
    summary["share"] = summary["rows"] / total
    summary["bad_rate"] = summary["bads"] / summary["rows"]
    folds = (joined[joined["partition"] == "train"].groupby("cv_fold")
             .agg(rows=("target", "size"), bads=("target", "sum")).reset_index())
    folds["bad_rate"] = folds["bads"] / folds["rows"]
    folds["cv_fold"] = folds["cv_fold"].astype(int)
    return summary, folds


def run_split(settings: Settings, db: DatabaseSettings, spec: DatasetSpec, *, dbname: str | None = None) -> SplitResult:
    base = settings.dataset_artefacts(spec.key)
    manifest = artefacts.read_manifest(base).get("stages", {})
    ingest = manifest.get("ingest")
    if not ingest or ingest.get("status") != "succeeded":
        raise ArtefactMissingError("No successful ingestion for this dataset. Run: python -m cri ingest")

    with connect(db, dbname) as conn:
        latest = conn.execute(
            "SELECT run_id::text FROM meta.ingest_runs WHERE dataset_key = %s AND status = 'succeeded' "
            "ORDER BY started_at DESC LIMIT 1", (spec.key,)).fetchone()
        if latest is None or latest[0] != ingest["run_id"]:
            raise DataValidationError("The database and the artefacts refer to different ingestion runs. "
                                      "Re-run: python -m cri ingest")
        # Rows whose outcome is not known yet (uploaded data) are not split: they have no label.
        rows = conn.execute(sql.SQL("SELECT {}, {} FROM {} WHERE {} IS NOT NULL").format(
            sql.Identifier(spec.id_column), sql.Identifier(spec.target_column),
            sql.Identifier("raw", spec.raw_table), sql.Identifier(spec.target_column))).fetchall()
        frame = pd.DataFrame(rows, columns=["entity_id", "target"])
        target = (frame.set_index("entity_id")["target"] == spec.positive_label).astype(int)
        assignment = make_split(frame["entity_id"].to_numpy(), target.to_numpy(), settings.split)
        digest = assignment_hash(assignment)
        split_id = str(uuid.uuid4())
        shares = {"train": settings.split.train_share, "calibration": settings.split.calibration_share,
                  "threshold": settings.split.threshold_share, "test": settings.split.test_share}
        versions = {"scikit-learn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__}
        with conn.transaction():
            conn.execute(
                """INSERT INTO meta.split_runs (split_id, dataset_key, ingest_run_id, seed, shares, cv_folds,
                       entity_rows, assignment_sha256, library_versions)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (split_id, spec.key, ingest["run_id"], settings.split.seed, json.dumps(shares),
                 settings.split.cv_folds, len(assignment), digest, json.dumps(versions)))
            with conn.cursor() as cur:
                with cur.copy("COPY meta.split_assignment (split_id, entity_id, partition, cv_fold) FROM STDIN") as cp:
                    for entity_id, partition, fold in assignment.itertuples(index=False, name=None):
                        cp.write_row((split_id, int(entity_id), partition, None if pd.isna(fold) else int(fold)))
            stored = conn.execute("SELECT count(*) FROM meta.split_assignment WHERE split_id = %s",
                                  (split_id,)).fetchone()[0]
            if stored != len(assignment):
                raise DataValidationError(f"Stored {stored} split rows, expected {len(assignment)}")

    summary, folds = summarise(assignment, target)
    (base / "split").mkdir(parents=True, exist_ok=True)
    (base / "split" / "split_assignment.csv").write_bytes(assignment_csv(assignment))
    artefacts.write_frame(base, "split/partition_summary.parquet", summary)
    artefacts.write_frame(base, "split/fold_summary.parquet", folds)
    artefacts.invalidate_after(base, "split")   # everything downstream used the old split
    artefacts.update_manifest(base, "split", {
        "split_id": split_id, "sha256": digest, "ingest_run_id": ingest["run_id"], "seed": settings.split.seed,
        "shares": shares, "cv_folds": settings.split.cv_folds, "rows": len(assignment),
        "source_kind": ingest.get("source_kind"),
    })
    log.info("Split created", extra={"ctx": {"split_id": split_id, "sha256": digest, "rows": len(assignment)}})
    return SplitResult(split_id, digest, assignment, summary)
