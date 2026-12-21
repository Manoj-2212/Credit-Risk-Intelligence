"""Uploaded datasets end to end on PostgreSQL 18: load, isolation from the UCI dataset,
switching, the full analysis and model pipeline, the single-use Test guard."""

from __future__ import annotations

import dataclasses
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from psycopg import sql

from cri import artefacts
from cri.datasets import list_datasets, load_dataset
from cri.db import apply_migrations, connect
from cri.errors import ConfigError, DataValidationError
from cri.evaluation import AlreadyEvaluatedError
from cri.ingest import run_ingest
from cri.onboarding import MappingChoice, profile_columns, read_upload, suggest_mapping
from cri.partitions import PartitionAccessError, load_labelled
from cri.pipeline import run_all
from cri.split import run_split
from cri.synthetic import write_source_csv
from cri.uploads import delete_upload, save_upload

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kaggle_like import credit_risk_frame, lending_frame  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def iso_settings(settings, tmp_path):
    """Settings whose datasets folder is a temporary copy, so uploads never touch the repo."""
    ddir = tmp_path / "datasets"
    ddir.mkdir()
    for p in (REPO / "datasets").glob("*.toml"):
        shutil.copy(p, ddir / p.name)
    return dataclasses.replace(settings, datasets_dir=ddir)


def _upload(settings, db, dbname, frame, name="Kaggle credit risk", key="u_kaggle_credit", **over):
    data = frame.to_csv(index=False).encode()
    df, info = read_upload(data, "credit_risk_dataset.csv")
    sug = suggest_mapping(df, profile_columns(df))
    choice = MappingChoice(name=name, key=key, roles={**sug["roles"], **over.get("roles", {})},
                           outcome=sug["outcome"], positive=sug["positive"], negative=sug["negative"],
                           business=sug["business"])
    return save_upload(settings, db, df, info, choice, dbname=dbname, replace=over.get("replace", False)), df


def test_upload_is_isolated_and_switchable(iso_settings, db_settings, test_db, spec, tmp_path):
    # the built-in dataset first, so isolation can be checked against it
    src = write_source_csv(spec, tmp_path / "uci.csv", n_rows=1500, seed=11)
    run_ingest(iso_settings, db_settings, spec, src, "synthetic", dbname=test_db)
    uci_split = run_split(iso_settings, db_settings, spec, dbname=test_db)
    uci_manifest = (iso_settings.dataset_artefacts(spec.key) / "manifest.json").read_bytes()

    out, df = _upload(iso_settings, db_settings, test_db, credit_risk_frame(1200))
    assert out["rows"] == 1200
    keys = {d["key"]: d["kind"] for d in list_datasets(iso_settings)}
    assert keys == {"uci_credit_card": "specification", "u_kaggle_credit": "uploaded"}
    ds = load_dataset(iso_settings, "u_kaggle_credit")
    assert ds.raw_table == "u_kaggle_credit" and "person_age" in ds.sensitive
    assert "person_age" not in {f.name for f in ds.features}, "sensitive columns are not risk factors"

    with connect(db_settings, test_db) as conn:
        counts = conn.execute(sql.SQL("SELECT count(*), sum(target) FROM raw.u_kaggle_credit")).fetchone()
        assert counts == (1200, int(df["loan_status"].sum()))
        view_cols = [r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='features' "
            "AND table_name='u_kaggle_credit_client' ORDER BY ordinal_position")]
        assert "target" not in view_cols and "person_age" not in view_cols
        # the UCI raw table and split are untouched
        assert conn.execute("SELECT count(*) FROM raw.uci_credit_card").fetchone()[0] == 1500
        assert conn.execute("SELECT count(*) FROM meta.split_assignment WHERE split_id = %s",
                            (uci_split.split_id,)).fetchone()[0] == 1500
    assert (iso_settings.dataset_artefacts(spec.key) / "manifest.json").read_bytes() == uci_manifest

    # an upload can never take a built-in key, or silently replace another upload
    with pytest.raises(ConfigError):
        _upload(iso_settings, db_settings, test_db, credit_risk_frame(300), key="uci_credit_card")
    with pytest.raises(ConfigError):
        _upload(iso_settings, db_settings, test_db, credit_risk_frame(300))
    # replacing it explicitly works and changes only it
    _upload(iso_settings, db_settings, test_db, credit_risk_frame(900, seed=9), replace=True)
    with connect(db_settings, test_db) as conn:
        assert conn.execute("SELECT count(*) FROM raw.u_kaggle_credit").fetchone()[0] == 900
        assert conn.execute("SELECT count(*) FROM raw.uci_credit_card").fetchone()[0] == 1500
    delete_upload(iso_settings, db_settings, "u_kaggle_credit", dbname=test_db)
    assert [d["key"] for d in list_datasets(iso_settings)] == ["uci_credit_card"]
    with pytest.raises(ConfigError):
        delete_upload(iso_settings, db_settings, "uci_credit_card", dbname=test_db)


def test_blocking_mapping_errors_load_nothing(iso_settings, db_settings, test_db):
    frame = credit_risk_frame(600)
    frame["loan_status"] = 0          # no defaults at all
    with pytest.raises(DataValidationError) as exc:
        _upload(iso_settings, db_settings, test_db, frame)
    assert any(f.check_id in ("map.no_positive", "map.too_few") for f in exc.value.findings)
    with connect(db_settings, test_db) as conn:
        apply_migrations(conn, iso_settings.migrations_dir)
        assert conn.execute("SELECT to_regclass('raw.u_kaggle_credit')").fetchone()[0] is None
    assert not (iso_settings.datasets_dir / "user" / "u_kaggle_credit.json").exists()


def test_unknown_outcomes_are_scored_but_never_labelled(iso_settings, db_settings, test_db):
    data = lending_frame(2500).to_csv(index=False).encode()
    df, info = read_upload(data, "loans.csv")
    sug = suggest_mapping(df, profile_columns(df))
    assert sug["roles"]["total_rec_prncp"] == "exclude", "after-the-outcome column excluded by default"
    choice = MappingChoice("Loans", "u_loans", sug["roles"], sug["outcome"], sug["positive"], sug["negative"],
                           sug["business"])
    save_upload(iso_settings, db_settings, df, info, choice, dbname=test_db)
    ds = load_dataset(iso_settings, "u_loans")
    split = run_split(iso_settings, db_settings, ds, dbname=test_db)
    current = int((df["loan_status"] == "Current").sum())
    assert len(split.assignment) == len(df) - current, "rows with unknown outcome are not split"
    results = run_all(iso_settings, db_settings, ds, start="analysis", dbname=test_db)
    scores = results["explain"]["scores"]
    assert len(scores) == len(df) and (scores["partition"] == "unlabelled").sum() == current
    base = iso_settings.dataset_artefacts("u_loans")
    assert (base / "analysis" / "trend.parquet").is_file(), "a mapped date gives a trend over time"
    assert (base / "monitoring" / "period_changes.parquet").is_file()


def test_full_pipeline_and_single_use_test(iso_settings, db_settings, test_db):
    _upload(iso_settings, db_settings, test_db, credit_risk_frame(3000))
    ds = load_dataset(iso_settings, "u_kaggle_credit")
    results = run_all(iso_settings, db_settings, ds, dbname=test_db)
    base = iso_settings.dataset_artefacts(ds.key)
    stages = artefacts.read_manifest(base)["stages"]
    for stage in ("split", "analysis", "models", "evaluation", "explain", "monitoring", "robustness"):
        assert stage in stages
    assert stages["models"]["partitions_read"] == ["train", "calibration", "threshold"]
    m = results["evaluation"]["metrics"].set_index(["model", "metric"])["value"]
    for model in ("logistic", "scorecard", "lightgbm"):
        assert 0.6 < m[(model, "roc_auc")] <= 1.0, "the generated data has real signal"
        assert m[(model, "observed_rate")] == pytest.approx(stages["evaluation"]["defaults"] /
                                                            stages["evaluation"]["accounts"])
    factors = pd.read_parquet(base / "analysis" / "factors.parquet")
    assert factors.iloc[0]["feature"] in ("loan_percent_income", "loan_grade", "loan_int_rate", "loan_amnt",
                                          "person_income"), "the generating factors rank first"

    # Test is read once: a second evaluation of the same frozen run is refused
    from cri.evaluation import run_evaluation
    with pytest.raises(AlreadyEvaluatedError):
        run_evaluation(iso_settings, db_settings, ds, dbname=test_db)
    # and nothing but the final evaluation may request Test
    with connect(db_settings, test_db) as conn:
        with pytest.raises(PartitionAccessError):
            load_labelled(conn, ds, stages["split"]["split_id"], ["test"], purpose="peek")
        log = conn.execute("SELECT purpose, granted FROM meta.partition_access_log WHERE dataset_key = %s AND "
                           "'test' = ANY(partitions) ORDER BY id", (ds.key,)).fetchall()
    assert [g for _, g in log] == [True, False]
    assert log[0][0].startswith("final evaluation")

    # a tampered bundle is refused
    (base / "models" / "bundle.joblib").write_bytes(b"tampered")
    with pytest.raises(DataValidationError):
        run_evaluation(iso_settings, db_settings, ds, dbname=test_db)


def test_model_training_is_reproducible(iso_settings, db_settings, test_db):
    _upload(iso_settings, db_settings, test_db, credit_risk_frame(1500))
    ds = load_dataset(iso_settings, "u_kaggle_credit")
    run_all(iso_settings, db_settings, ds, dbname=test_db)
    base = iso_settings.dataset_artefacts(ds.key)
    first = pd.read_parquet(base / "models" / "cv_folds.parquet")
    run_all(iso_settings, db_settings, ds, start="models", dbname=test_db)
    second = pd.read_parquet(base / "models" / "cv_folds.parquet")
    pd.testing.assert_frame_equal(first, second)
    frozen = json.loads((base / "models" / "frozen.json").read_text())
    assert frozen["primary_model"] in ("logistic", "scorecard", "lightgbm")
    assert np.isclose(frozen["risk_limit"], 1 / 6, atol=1e-4)
