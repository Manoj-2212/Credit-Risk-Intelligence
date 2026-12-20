"""Phase 2 against PostgreSQL 18: feature build, independent recomputation, leakage and
partition-guard tests."""

import numpy as np
import pandas as pd
import pytest

from cri import artefacts
from cri.db import connect
from cri.eda import run_eda
from cri.features import feature_catalog, object_names, read_features, run_features
from cri.ingest import run_ingest
from cri.partitions import PartitionAccessError, load_labelled
from cri.split import run_split
from cri.synthetic import generate_frame, write_source_csv

N = 2_000


@pytest.fixture
def built(spec, settings, db_settings, test_db):
    path = write_source_csv(spec, settings.data_dir / "synthetic.csv", n_rows=N, seed=21)
    run_ingest(settings, db_settings, spec, path, "synthetic", dbname=test_db)
    run_split(settings, db_settings, spec, dbname=test_db)
    out = run_features(settings, db_settings, spec, dbname=test_db)
    return out


def _features(db_settings, test_db, spec):
    with connect(db_settings, test_db) as conn:
        return read_features(conn, spec).set_index("entity_id")


def _refresh(db_settings, test_db, spec):
    with connect(db_settings, test_db) as conn:
        conn.execute(f"REFRESH MATERIALIZED VIEW {object_names(spec)['features']}")


def test_feature_view_shape_and_record(spec, db_settings, test_db, built, settings):
    feats = _features(db_settings, test_db, spec)
    assert len(feats) == N and feats.index.is_unique
    assert list(feats.columns) == [f.name for f in feature_catalog(spec)]
    with connect(db_settings, test_db) as conn:
        rec = conn.execute("SELECT sql_sha256, feature_rows FROM meta.feature_builds").fetchone()
        audit_cols = [d.name for d in conn.execute(
            f"SELECT * FROM {object_names(spec)['audit']} LIMIT 1").description]
    assert rec == (built["sql_sha256"], N)
    assert audit_cols == ["entity_id", "sex", "age", "age_band"]
    manifest = artefacts.read_manifest(settings.dataset_artefacts(spec.key))["stages"]["features"]
    assert manifest["build_id"] == built["build_id"]


def _recompute(raw: pd.DataFrame) -> pd.DataFrame:
    """Independent pandas implementation of the behaviour features (no SQL)."""
    status = raw[[f"status_m{i}" for i in range(1, 7)]].to_numpy(float)
    bill = raw[[f"bill_amt_m{i}" for i in range(1, 7)]].to_numpy(float)
    paid = raw[[f"paid_amt_m{i}" for i in range(1, 7)]].to_numpy(float)
    limit = raw["credit_limit"].to_numpy(float)
    delay = np.maximum(status, 0)
    util = bill / limit[:, None]
    settled = np.full_like(bill, np.nan)
    settled[:, :5] = bill[:, 1:]                      # payment in month m settles the bill of month m+1
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(settled > 0, paid / settled, np.nan)
    x = np.arange(6, 0, -1, dtype=float)              # chronological index: m6 = 1 ... m1 = 6
    slope = np.array([np.polyfit(x, u, 1)[0] for u in util])
    since = np.array([np.argmax(r >= 2) if (r >= 2).any() else np.nan for r in status])
    pos_bill = np.maximum(bill, 0).sum(axis=1)
    out = pd.DataFrame({
        "delay_months_latest": delay[:, 0], "max_delay_3m": delay[:, :3].max(1), "max_delay_6m": delay.max(1),
        "months_delay2plus_3m": (status[:, :3] >= 2).sum(1), "months_delay2plus_6m": (status >= 2).sum(1),
        "months_since_delay2plus": since,
        "months_paid_duly_6m": (status == -1).sum(1), "months_no_consumption_6m": (status == -2).sum(1),
        "months_revolving_6m": (status == 0).sum(1),
        "utilisation_latest": util[:, 0], "utilisation_avg_6m": util.mean(1), "utilisation_max_6m": util.max(1),
        "utilisation_trend_6m": slope, "bill_change_6m_rel_limit": (bill[:, 0] - bill[:, 5]) / limit,
        "payment_ratio_latest": ratio[:, 0],
        "payment_ratio_avg": pd.DataFrame(ratio).mean(axis=1, skipna=True).to_numpy(),
        "payment_ratio_min": pd.DataFrame(ratio).min(axis=1, skipna=True).to_numpy(),
        "payment_ratio_months": (~np.isnan(ratio)).sum(1),
        "paid_to_billed_6m": np.where(pos_bill > 0, paid.sum(1) / np.where(pos_bill > 0, pos_bill, 1), np.nan),
        "paid_total_6m_rel_limit": paid.sum(1) / limit,
        "months_credit_balance_6m": (bill < 0).sum(1), "months_inactive_6m": ((bill == 0) & (paid == 0)).sum(1),
    }, index=raw["client_id"].to_numpy())
    return out


def test_sql_features_match_independent_pandas_recomputation(spec, db_settings, test_db, built):
    raw = generate_frame(spec, N, seed=21)
    sample = raw.sample(200, random_state=7)
    expected = _recompute(sample)
    feats = _features(db_settings, test_db, spec).loc[expected.index]
    for col in expected.columns:
        got = pd.to_numeric(feats[col], errors="coerce").to_numpy(float)
        np.testing.assert_allclose(got, expected[col].to_numpy(float), rtol=1e-9, atol=1e-9, equal_nan=True,
                                   err_msg=col)


def test_features_do_not_depend_on_labels(spec, db_settings, test_db, built):
    before = _features(db_settings, test_db, spec)
    with connect(db_settings, test_db) as conn:
        conn.execute(f'UPDATE raw."{spec.raw_table}" SET "{spec.target_column}" = 1 - "{spec.target_column}"')
    _refresh(db_settings, test_db, spec)
    after = _features(db_settings, test_db, spec)
    pd.testing.assert_frame_equal(before, after)


def test_subset_build_equals_full_build(spec, settings, db_settings, test_db, built, tmp_path):
    """Features for an account must not depend on which other accounts exist."""
    import dataclasses
    import psycopg
    from psycopg import sql

    full = _features(db_settings, test_db, spec)
    subset_csv = tmp_path / "subset.csv"
    lines = (settings.data_dir / "synthetic.csv").read_text(encoding="utf-8").splitlines()
    subset_csv.write_text("\n".join(lines[:2] + lines[2::10]) + "\n", encoding="utf-8")   # every 10th account
    other = f"{test_db}_subset"
    with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(other)))
    try:
        sub_settings = dataclasses.replace(settings, artefacts_dir=tmp_path / "sub_artefacts")
        run_ingest(sub_settings, db_settings, spec, subset_csv, "synthetic", dbname=other)
        run_features(sub_settings, db_settings, spec, dbname=other)
        sub = _features(db_settings, other, spec)
    finally:
        with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(other)))
    assert len(sub) == N // 10
    pd.testing.assert_frame_equal(sub, full.loc[sub.index])


def test_partition_guard_refuses_test_and_logs(spec, db_settings, test_db, built, settings):
    split_id = artefacts.read_manifest(settings.dataset_artefacts(spec.key))["stages"]["split"]["split_id"]
    with connect(db_settings, test_db) as conn:
        train = load_labelled(conn, spec, split_id, ["train"], "test: train only")
        with pytest.raises(PartitionAccessError):
            load_labelled(conn, spec, split_id, ["train", "test"], "test: sneaky")
        log = conn.execute("SELECT purpose, granted FROM meta.partition_access_log ORDER BY id").fetchall()
    assert set(train["partition"]) == {"train"} and len(train) == int(N * 0.6)
    assert train["cv_fold"].notna().all()
    assert log == [("test: train only", True), ("test: sneaky", False)]


def test_eda_uses_train_only(spec, settings, db_settings, test_db, built):
    first = run_eda(settings, db_settings, spec, dbname=test_db)
    assert int(first["kpis"].iloc[0]["accounts"]) == int(N * 0.6)
    split_id = artefacts.read_manifest(settings.dataset_artefacts(spec.key))["stages"]["split"]["split_id"]
    with connect(db_settings, test_db) as conn:
        conn.execute(
            f'UPDATE raw."{spec.raw_table}" r SET "{spec.target_column}" = 1 - r."{spec.target_column}" '
            f"FROM meta.split_assignment s WHERE s.split_id = %s AND s.entity_id = r.\"{spec.id_column}\" "
            "AND s.partition <> 'train'", (split_id,))
        stored = conn.execute("SELECT count(*) FROM meta.eda_segment_rates").fetchone()[0]
    second = run_eda(settings, db_settings, spec, dbname=test_db)
    cols = ["segment", "level", "accounts", "defaults", "default_rate", "ci_low", "ci_high"]
    pd.testing.assert_frame_equal(first["rates"][cols], second["rates"][cols])
    assert stored == len(first["rates"])


def test_reingest_drops_stale_feature_objects(spec, settings, db_settings, test_db, built):
    path = settings.data_dir / "synthetic.csv"
    run_ingest(settings, db_settings, spec, path, "synthetic", dbname=test_db)
    stages = artefacts.read_manifest(settings.dataset_artefacts(spec.key))["stages"]
    assert "features" not in stages and "split" not in stages
    with connect(db_settings, test_db) as conn:
        assert conn.execute(f"SELECT to_regclass('{object_names(spec)['features']}')").fetchone()[0] is None
