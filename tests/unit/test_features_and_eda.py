import math
import re

import numpy as np
import pandas as pd
import pytest
from statsmodels.stats.proportion import proportion_confint

from cri.eda import segment_rates, wilson_interval
from cri.errors import ConfigError
from cri.features import build_sql, feature_catalog, sql_hash
from cri.spec import load_spec


@pytest.mark.parametrize("k,n", [(0, 10), (1, 10), (5, 10), (10, 10), (1327, 6000), (3, 500), (6636, 30000)])
def test_wilson_matches_statsmodels(k, n):
    lo, hi = wilson_interval(k, n)
    ref_lo, ref_hi = proportion_confint(k, n, alpha=0.05, method="wilson")
    assert lo == pytest.approx(ref_lo, abs=1e-12) and hi == pytest.approx(ref_hi, abs=1e-12)
    assert 0 <= lo <= k / n <= hi <= 1


def test_wilson_empty_segment_is_nan():
    assert all(math.isnan(v) for v in wilson_interval(0, 0))


def test_catalogue_sets(spec):
    cat = feature_catalog(spec)
    names = [f.name for f in cat]
    assert len(names) == len(set(names))
    s0 = {f.name for f in cat if "S0" in f.sets}
    s1 = {f.name for f in cat if "S1" in f.sets}
    assert s0 < s1                                       # S0 is a strict subset of S1
    forbidden = {spec.target_column, spec.id_column} | {c.name for c in spec.by_role("sensitive")}
    for name in s1:
        assert not any(name == f or name.startswith(f + "_") for f in forbidden), name


def test_feature_sql_never_reads_label_or_sensitive_columns(spec):
    statements = dict(build_sql(spec))
    feature_sql = statements["feature view"]
    for col in [spec.target_column, "sex", "age"]:
        assert re.search(rf'\b{col}\b', feature_sql) is None, col
    # The audit view holds the sensitive attributes and is never referenced by the feature view.
    assert "_audit" not in feature_sql
    assert '"sex"' in statements["audit view"] and "age_band" in statements["audit view"]


def test_sql_hash_is_stable(spec):
    assert sql_hash(spec) == sql_hash(spec) and len(sql_hash(spec)) == 64


def test_payment_alignment_is_configurable(spec):
    import dataclasses

    same = dataclasses.replace(spec, features={**spec.features, "payment_settles": "same_period"})
    assert "LEAD(bill_amt)" in dict(build_sql(spec))["feature view"]
    assert "LEAD(bill_amt)" not in dict(build_sql(same))["feature view"]
    bad = dataclasses.replace(spec, features={**spec.features, "payment_settles": "next_week"})
    with pytest.raises(ConfigError):
        build_sql(bad)


def test_groups_must_cover_every_code(tmp_path):
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "datasets" / "uci_credit_card.toml").read_text(encoding="utf-8")
    broken = text.replace('"other_unknown" = [3, 0]', '"other_unknown" = [3]')
    path = tmp_path / "s.toml"
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ConfigError, match="cover every code"):
        load_spec(path)


def _frame(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "credit_limit": rng.choice([10_000, 50_000, 100_000, 200_000, 500_000], n),
        "status_latest_group": rng.choice(["paid_duly", "revolving", "delay_2"], n),
        "max_delay_6m": rng.integers(0, 5, n).astype(float),
        "utilisation_latest": rng.normal(0.5, 0.4, n),
        "payment_ratio_avg": np.where(rng.random(n) < 0.05, np.nan, rng.exponential(0.5, n)),
        "months_inactive_6m": rng.integers(0, 7, n),
        "education_group": rng.choice(["university", "high_school", "other_unknown"], n),
        "marital_status_group": rng.choice(["married", "single"], n),
        "target": (rng.random(n) < 0.22).astype(int),
    })


def test_segments_cover_every_account_once(spec):
    frame = _frame()
    rates = segment_rates(frame, spec)
    for seg, grp in rates.groupby("segment"):
        assert grp["accounts"].sum() == len(frame), seg
        assert grp["defaults"].sum() == frame["target"].sum(), seg
        assert grp["share_of_accounts"].sum() == pytest.approx(1.0)
    flagged = rates[(rates["accounts"] < 500) | (rates["defaults"] < 30)]
    assert flagged["small_sample"].all()
    assert not rates.loc[~rates.index.isin(flagged.index), "small_sample"].any()
