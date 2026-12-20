import numpy as np
import pandas as pd
import pytest

from p2plus.errors import DataValidationError
from p2plus.settings import SplitSettings
from p2plus.split import assignment_csv, assignment_hash, make_split, summarise

CFG = SplitSettings(seed=42, test_share=0.2, calibration_share=0.1, threshold_share=0.1, cv_folds=5)


def _data(n=10_000, rate=0.22, seed=0):
    rng = np.random.default_rng(seed)
    ids = rng.permutation(np.arange(1, n + 1))
    y = (rng.random(n) < rate).astype(int)
    return ids, y


def test_partitions_sizes_disjoint_and_complete():
    ids, y = _data()
    a = make_split(ids, y, CFG)
    assert len(a) == len(ids) and a["entity_id"].is_unique
    assert set(a["entity_id"]) == set(ids)
    counts = a["partition"].value_counts()
    assert counts["test"] == 2000 and counts["calibration"] == 1000 and counts["threshold"] == 1000
    assert counts["train"] == 6000


def test_folds_only_in_train_and_balanced():
    ids, y = _data()
    a = make_split(ids, y, CFG)
    assert a.loc[a["partition"] != "train", "cv_fold"].isna().all()
    folds = a.loc[a["partition"] == "train", "cv_fold"]
    assert sorted(folds.unique()) == [0, 1, 2, 3, 4]
    assert folds.value_counts().max() - folds.value_counts().min() <= 1


def test_stratification_within_one_row():
    ids, y = _data()
    a = make_split(ids, y, CFG)
    target = pd.Series(y, index=ids)
    summary, folds = summarise(a, target)
    overall = y.mean()
    for row in summary.itertuples():
        assert abs(row.bad_rate - overall) <= 1 / row.rows + 1e-12
    for row in folds.itertuples():
        assert abs(row.bad_rate - overall) <= 1 / row.rows + 1e-12


def test_hash_is_reproducible_and_order_independent():
    ids, y = _data()
    h1 = assignment_hash(make_split(ids, y, CFG))
    order = np.random.default_rng(5).permutation(len(ids))
    h2 = assignment_hash(make_split(ids[order], y[order], CFG))
    assert h1 == h2
    other = SplitSettings(seed=43, test_share=0.2, calibration_share=0.1, threshold_share=0.1, cv_folds=5)
    assert assignment_hash(make_split(ids, y, other)) != h1


def test_csv_uses_lf_only():
    ids, y = _data(500)
    data = assignment_csv(make_split(ids, y, CFG))
    assert b"\r" not in data and data.startswith(b"entity_id,partition,cv_fold\n")


def test_rejects_bad_inputs():
    with pytest.raises(DataValidationError):
        make_split(np.array([1, 1, 2]), np.array([0, 1, 0]), CFG)
    with pytest.raises(DataValidationError):
        make_split(np.array([1, 2, 3]), np.array([0, 2, 0]), CFG)
