"""Phase 5 on PostgreSQL 18: fairness audit, feature-set comparison and the payment-alignment
(A1) sensitivity, all without reading the Test partition."""

import pandas as pd
import pytest

from cri import artefacts
from cri.datasets import load_dataset
from cri.db import connect
from cri.features import run_features
from cri.ingest import run_ingest
from cri.pipeline import run_all
from cri.split import run_split
from cri.synthetic import write_source_csv


@pytest.fixture
def robust(spec, settings, db_settings, test_db):
    path = write_source_csv(spec, settings.data_dir / "synthetic.csv", n_rows=3000, seed=5)
    run_ingest(settings, db_settings, spec, path, "synthetic", dbname=test_db)
    run_split(settings, db_settings, spec, dbname=test_db)
    run_features(settings, db_settings, spec, dbname=test_db)
    ds = load_dataset(settings, spec.key)
    results = run_all(settings, db_settings, ds, start="analysis", dbname=test_db)
    return ds, results


def test_robustness_outputs_and_no_test_access(robust, settings, db_settings, test_db):
    ds, results = robust
    base = settings.dataset_artefacts(ds.key)
    stage = artefacts.read_manifest(base)["stages"]["robustness"]
    assert stage["partitions_read"] == ["train", "calibration", "threshold"]

    fair = results["robustness"]["fairness"]
    assert set(fair["attribute"]) == {"sex", "age_band"}, "sensitive groups come from the audit view"
    assert set(fair[fair["attribute"] == "sex"]["group"]) <= {"Male", "Female"}
    held = int(stage["fairness_rows"])
    for _, g in fair.groupby("attribute"):
        assert g["n"].sum() <= held
    assert fair["status"].isin(["Within guideline", "Review", "Too few to judge"]).all()

    comp = results["robustness"]["comparison"]
    assert set(comp["variant"]) == {"S0", "S1", "A1"}
    # the S1 comparison reruns the frozen models' own cross-validation and must reproduce it
    cv = pd.read_parquet(base / "models" / "cv_summary.parquet").set_index("model")
    s1 = comp[comp["variant"] == "S1"].set_index("model")
    for m in cv.index:
        assert s1.loc[m, "cv_auc_mean"] == pytest.approx(cv.loc[m, "roc_auc_mean"], abs=1e-9)
    assert (comp[comp["variant"] == "A1"]["changed_features"] > 0).all(), "the alternative build differs"

    with connect(db_settings, test_db) as conn:
        left = conn.execute("SELECT count(*) FROM pg_class WHERE relname LIKE %s", (f"{ds.key}_a1alt%",)).fetchone()[0]
        log = conn.execute("SELECT purpose, granted FROM meta.partition_access_log WHERE dataset_key = %s "
                           "AND purpose LIKE 'robustness%%'", (ds.key,)).fetchall()
        test_reads = conn.execute("SELECT purpose FROM meta.partition_access_log WHERE dataset_key = %s AND "
                                  "'test' = ANY(partitions)", (ds.key,)).fetchall()
    assert left == 0, "temporary A1 views are removed"
    assert log and all(g for _, g in log)
    assert [p for (p,) in test_reads] == [p for (p,) in test_reads if p.startswith("final evaluation")]
    assert len(test_reads) == 1
