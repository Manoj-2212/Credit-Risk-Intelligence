"""Guarded access to labelled rows by partition.

This is the only way the pipeline reads labels together with features. It enforces
the rule that the Test partition is never read before the final evaluation: a request
that includes Test is refused (and logged) unless the caller passes
final_evaluation=True, which only the Phase 3 evaluation step will do, after models and
thresholds are frozen. Every request, granted or refused, is written to
meta.partition_access_log.
"""

from __future__ import annotations

import pandas as pd
import psycopg
from psycopg import sql

from cri.errors import CRIError
from cri.features import object_names
from cri.split import PARTITIONS
from cri.spec import DatasetSpec  # noqa: F401  (Dataset objects work too)


class PartitionAccessError(CRIError):
    """The Test partition was requested outside the final evaluation."""


def _log(conn: psycopg.Connection, spec: DatasetSpec, split_id: str | None, purpose: str,
         partitions: list[str], granted: bool, rows: int | None) -> None:
    with conn.transaction():
        conn.execute(
            "INSERT INTO meta.partition_access_log (dataset_key, split_id, purpose, partitions, granted, "
            "rows_returned) VALUES (%s, %s, %s, %s, %s, %s)",
            (spec.key, split_id, purpose, partitions, granted, rows))


def feature_view(ds) -> str:
    """Qualified feature view of a Dataset, or of a DatasetSpec (Phase 2 callers)."""
    view = getattr(ds, "feature_view", None)
    return view if isinstance(view, str) else object_names(ds)["features"]


def load_unlabelled(conn: psycopg.Connection, ds, split_id: str | None = None) -> pd.DataFrame:
    """Features of every account with its partition, and no label. Label-free uses only:
    scoring, explanations and comparisons of input distributions."""
    if split_id:
        query = sql.SQL("SELECT f.*, s.partition FROM {features} f LEFT JOIN meta.split_assignment s "
                        "ON s.entity_id = f.entity_id AND s.split_id = %s ORDER BY f.entity_id"
                        ).format(features=sql.SQL(feature_view(ds)))
        cur = conn.execute(query, (split_id,))
    else:
        cur = conn.execute(sql.SQL("SELECT f.* FROM {features} f ORDER BY f.entity_id").format(
            features=sql.SQL(feature_view(ds))))
    frame = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    if "target" in frame.columns:  # defensive: a feature view must never carry the label
        raise PartitionAccessError("The feature view exposes the target column")
    return frame


def load_labelled(conn: psycopg.Connection, spec: DatasetSpec, split_id: str, partitions: list[str],
                  purpose: str, *, final_evaluation: bool = False) -> pd.DataFrame:
    """Features + label + partition + CV fold for the requested partitions only."""
    partitions = sorted(set(partitions))
    unknown = set(partitions) - set(PARTITIONS)
    if not partitions or unknown:
        raise ValueError(f"Unknown partitions: {sorted(unknown) or 'none requested'}")
    if "test" in partitions and not final_evaluation:
        _log(conn, spec, split_id, purpose, partitions, False, None)
        raise PartitionAccessError(
            f"Refused: '{purpose}' asked for the Test partition. Test rows are read once, in the final "
            "evaluation, after models, calibrators and thresholds are frozen.")
    query = sql.SQL(
        "SELECT f.*, r.{target}::smallint AS target, s.partition, s.cv_fold "
        "FROM {features} f "
        "JOIN meta.split_assignment s ON s.entity_id = f.entity_id AND s.split_id = %s "
        "JOIN {raw} r ON r.{id} = f.entity_id "
        "WHERE s.partition = ANY(%s) ORDER BY f.entity_id"
    ).format(target=sql.Identifier(spec.target_column), features=sql.SQL(feature_view(spec)),
             raw=sql.Identifier("raw", spec.raw_table), id=sql.Identifier(spec.id_column))
    cur = conn.execute(query, (split_id, partitions))
    frame = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    returned = set(frame["partition"].unique()) if len(frame) else set()
    if not returned <= set(partitions):          # defensive: the query must never leak other rows
        raise PartitionAccessError(f"Query returned partitions {sorted(returned)}")
    _log(conn, spec, split_id, purpose, partitions, True, len(frame))
    return frame
