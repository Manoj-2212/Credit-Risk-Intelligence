"""Pure functions behind uploads, analysis, models and monitoring (no database)."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cri.binning import MISSING, bin_table, fit_binner
from cri.modeling import Calibrator, choose_calibrator, expected_cost, risk_band, threshold_curve
from cri.monitoring import psi, psi_status
from cri.onboarding import (MappingChoice, UploadError, profile_columns, read_upload, suggest_mapping,
                            suggest_outcome_values, validate_mapping)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kaggle_like import credit_risk_frame, lending_frame  # noqa: E402


def _choice(df, **over):
    sug = suggest_mapping(df, profile_columns(df))
    return MappingChoice(name="t", key="u_t", roles={**sug["roles"], **over.pop("roles", {})},
                         outcome=over.pop("outcome", sug["outcome"]), positive=over.pop("positive", sug["positive"]),
                         negative=over.pop("negative", sug["negative"]), business=sug["business"]), sug


# --------------------------------------------------------------------------------
# reading and mapping uploads

def test_reads_semicolon_csv_and_excel(tmp_path):
    df = credit_risk_frame(300)
    semi, info = read_upload(df.to_csv(index=False, sep=";").encode("cp1252"), "loans.csv")
    assert info.delimiter == ";" and semi.shape == df.shape
    path = tmp_path / "loans.xlsx"
    df.to_excel(path, index=False, sheet_name="Loans")
    xl, xinfo = read_upload(path.read_bytes(), "loans.xlsx")
    assert xinfo.kind == "excel" and xinfo.sheet == "Loans" and xl.shape == df.shape


@pytest.mark.parametrize("data,name", [(b"", "a.csv"), (b"x", "a.pdf"), (b"only\n1\n2\n", "a.csv")])
def test_unreadable_uploads_are_refused(data, name):
    with pytest.raises(UploadError):
        read_upload(data, name)


def test_suggestions_find_outcome_id_sensitive_and_after_the_fact_columns():
    df = lending_frame(500)
    sug = suggest_mapping(df, profile_columns(df))
    assert sug["roles"]["loan_status"] == "outcome"
    assert sug["roles"]["id"] == "identifier"
    assert sug["roles"]["total_rec_prncp"] == "exclude", "recorded after the outcome"
    assert sug["business"]["date"] == "issue_d"
    assert "Current" not in sug["positive"] + sug["negative"], "running loans have no outcome yet"


def test_outcome_values_are_normalised():
    pos, neg = suggest_outcome_values(pd.Series([1.0, 0.0, 1, 0, None]))
    assert pos == ["1"] and neg == ["0"]
    pos, neg = suggest_outcome_values(pd.Series(["Charged Off", "Fully Paid", "Current"]))
    assert pos == ["Charged Off"] and neg == ["Fully Paid"]


def test_validation_blocks_missing_classes_and_tiny_files():
    df = credit_risk_frame(400)
    choice, _ = _choice(df, positive=[], negative=["0", "1"])
    assert any(f.severity == "error" for f in validate_mapping(df, choice))
    small = df.head(100)
    choice, _ = _choice(small)
    assert any(f.severity == "error" and "row" in f.title.lower() for f in validate_mapping(small, choice))


def test_valid_mapping_has_no_errors():
    df = credit_risk_frame(2500)
    choice, _ = _choice(df)
    assert not [f for f in validate_mapping(df, choice) if f.severity == "error"]


def test_profile_flags_far_out_values():
    df = pd.DataFrame({"x": [1.0] * 50 + [2.0] * 50 + [1e6], "y": ["a"] * 101})
    prof = profile_columns(df).set_index("column")
    assert prof.loc["x", "unusual"] == 1 and prof.loc["y", "detected"] == "category"


# --------------------------------------------------------------------------------
# binning, models, monitoring

def test_binning_keeps_missing_as_its_own_group_and_woe_is_smoothed():
    x = pd.Series([1, 2, 3, 4, None] * 40, dtype=float)
    y = pd.Series([0, 0, 1, 1, 0] * 40)
    b = fit_binner("x", "numeric", x, max_bins=4)
    labels = pd.Series(b.transform(x))
    assert MISSING in set(labels.astype(str))
    tab = bin_table(labels, y)
    assert np.isfinite(tab["woe"]).all(), "+0.5 smoothing keeps WoE finite for pure bins"
    assert tab["accounts"].sum() == len(x)


def test_risk_bands_and_cost():
    assert list(risk_band([0.05, 0.1, 0.2, 0.39, 0.4, 1.0])) == ["Low", "Moderate", "High", "High", "Very high",
                                                                 "Very high"]
    p = np.array([0.9, 0.1, 0.6, 0.05])
    y = np.array([1, 1, 0, 0])
    c = expected_cost(p, y, 0.5, loss=5, margin=1)
    assert c["missed_defaults"] == 1 and c["good_flagged"] == 1
    assert c["cost_per_1000"] == pytest.approx(1000 * (5 + 1) / 4)


def test_threshold_curve_includes_the_frozen_limit():
    rng = np.random.default_rng(0)
    p = rng.uniform(size=500)
    y = (rng.uniform(size=500) < p).astype(int)
    curve = threshold_curve(p, y, 5, 1, extra=(1 / 6,))
    assert (curve["limit"] == 1 / 6).sum() == 1 and len(curve) == 100


def test_calibrator_prefers_identity_when_already_calibrated():
    rng = np.random.default_rng(1)
    p = rng.uniform(0.02, 0.9, 4000)
    y = (rng.uniform(size=4000) < p).astype(int)
    cal, table = choose_calibrator(p, y)
    assert cal.method == "identity" and set(table["method"]) == {"identity", "platt", "isotonic"}
    assert np.allclose(Calibrator("identity").apply(p), p)


def test_psi_is_zero_for_identical_and_large_for_shifted():
    a = pd.Series(list("aabbccdd") * 50)
    assert psi(a, a) == pytest.approx(0, abs=1e-9)
    shifted = pd.Series(list("aaaaaaad") * 50)
    assert psi(a, shifted) >= 0.25
    assert psi_status(0.05) == "Stable" and psi_status(0.3).startswith("Significant")


# --------------------------------------------------------------------------------
# file layouts found in public credit datasets (review of 2026-12-21)

def test_reads_space_separated_file_without_header():
    rows = ["A11 6 A34 1169 1", "A12 48 A32 5951 2", "A14 12 A34 2096 1"] * 10
    frame, info = read_upload("\n".join(rows).encode(), "german.data")
    assert frame.shape == (30, 5) and info.header_row is None and info.delimiter == "space"
    assert list(frame.columns)[:2] == ["column_1", "column_2"] and frame.iloc[0, 0] == "A11"


def test_second_header_row_is_detected(tmp_path):
    df = credit_risk_frame(300)
    top = pd.DataFrame([list(df.columns)], columns=[f"X{i}" for i in range(df.shape[1])])
    body = df.copy()
    body.columns = top.columns
    path = tmp_path / "two_headers.xlsx"
    pd.concat([top, body]).to_excel(path, index=False)
    frame, info = read_upload(path.read_bytes(), "two_headers.xlsx")
    assert info.header_row == 2 and list(frame.columns) == list(df.columns) and len(frame) == 300


def test_header_options_can_be_forced():
    text = b"a,b,c\n1,2,3\n4,5,6\n"
    frame, info = read_upload(text, "x.csv", header="none")
    assert info.header_row is None and len(frame) == 3


def test_outcome_suggestion_prefers_target_names_over_status_and_past_defaults():
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"status": rng.choice(["<0", "0-200", ">200", "none"], 400),
                       "amount": rng.integers(100, 9000, 400),
                       "default_on_file": rng.choice(["Y", "N"], 400),
                       "credit_risk": rng.choice([0, 1], 400, p=[0.3, 0.7])})
    sug = suggest_mapping(df, profile_columns(df))
    assert sug["outcome"] == "credit_risk"
    assert sug["roles"]["status"] == "category"


def test_bare_codes_suggest_the_rarer_value_as_default():
    pos, neg = suggest_outcome_values(pd.Series([1] * 70 + [2] * 30))
    assert pos == ["2"] and neg == ["1"]


def test_column_that_gives_away_the_outcome_is_blocked_and_reversed_outcome_warned():
    df = credit_risk_frame(2500)
    choice, sug = _choice(df)
    leak = df[sug["outcome"]].map(lambda v: 1 if str(v) in sug["positive"] else 0) * 1000 + 5
    df = df.assign(recovered_amount_x=leak)
    choice.roles["recovered_amount_x"] = "numeric"
    found = validate_mapping(df, choice)
    assert any(f.check_id == "map.leak_auc" and f.severity == "error" for f in found)
    flipped = MappingChoice(**{**choice.__dict__, "positive": choice.negative, "negative": choice.positive})
    assert any(f.check_id == "map.outcome_reversed" for f in validate_mapping(df, flipped))


# ---------------------------------------------------------------- Phase 5: fairness rules

def test_fairness_table_rules():
    import numpy as np

    from cri.robustness import _age_band, _group_order, fairness_table

    rng = np.random.default_rng(0)
    n = 4000
    groups = pd.DataFrame({"entity_id": np.arange(n), "g": np.where(np.arange(n) < 3000, "A", "B")})
    groups.loc[3950:, "g"] = "C"                      # 50 rows: too few to judge
    p = np.where(groups["g"] == "B", 0.9, 0.1)        # B is flagged far more often
    frame = pd.DataFrame({"entity_id": np.arange(n), "target": (rng.random(n) < p).astype(int)})  # well calibrated
    out = fairness_table(frame, groups, {"g": "Group"}, p, limit=0.5).set_index("group")
    assert out.loc["A", "reference_group"] == "A" and out.loc["A", "status"] == "Within guideline"
    assert out.loc["B", "status"] == "Review" and out.loc["B", "not_flagged_ratio"] < 0.8
    assert out.loc["C", "status"] == "Too few to judge"
    assert out.loc["B", "flagged_share"] == 1.0 and out.loc["A", "flagged_share"] == 0.0

    bands = _age_band(pd.Series([19, 25, 34, 70, None]))
    assert list(bands[:4]) == ["under 25", "25-34", "25-34", "65+"] and bands[4] is None
    assert sorted(["40-49", "under 21", "60+", "21-29"], key=_group_order) == ["under 21", "21-29", "40-49", "60+"]
