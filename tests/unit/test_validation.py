import pandas as pd
import pytest

from p2plus.synthetic import generate_frame
from p2plus.validation import coerce_types, has_errors, validate


def _raw(spec, n=600, seed=1):
    """Synthetic data in source layout, as strings, like a CSV read."""
    frame = generate_frame(spec, n_rows=n, seed=seed)
    raw = frame.rename(columns={c.name: c.source for c in spec.columns})
    return raw.astype(object).map(lambda v: str(int(v)) if float(v).is_integer() else str(v))


def _run(spec, raw):
    typed, findings = coerce_types(raw, spec)
    if not has_errors(findings):
        findings += validate(typed, spec, source_rows=len(raw))
    return typed, findings


def _by(findings, check_id, column=None, severity=None):
    return [f for f in findings if f.check_id == check_id and (column is None or f.column == column)
            and (severity is None or f.severity == severity)]


def test_clean_synthetic_has_no_errors(spec):
    typed, findings = _run(spec, _raw(spec))
    assert not has_errors(findings)
    assert str(typed["status_m1"].dtype) == "Int64"
    assert str(typed["bill_amt_m1"].dtype) == "Float64"


def test_non_numeric_value_is_an_error(spec):
    raw = _raw(spec)
    raw.loc[3, "LIMIT_BAL"] = "20,000 NT"
    _, findings = _run(spec, raw)
    hit = _by(findings, "type.numeric", "credit_limit")
    assert hit and hit[0].severity == "error" and hit[0].affected_rows == 1


def test_fractional_code_is_an_error(spec):
    raw = _raw(spec)
    raw.loc[0, "EDUCATION"] = "2.5"
    _, findings = _run(spec, raw)
    assert _by(findings, "type.integer", "education", "error")


def test_missing_required_value_is_an_error(spec):
    raw = _raw(spec)
    raw.loc[[1, 2], "AGE"] = None
    _, findings = _run(spec, raw)
    assert _by(findings, "completeness", "age")[0].affected_rows == 2


def test_unknown_code_is_an_error_and_undocumented_is_a_warning(spec):
    raw = _raw(spec)
    raw["PAY_0"] = "-1"
    raw.loc[0, "PAY_0"] = "-3"           # in neither list
    raw.loc[[1, 2, 3], "PAY_0"] = "-2"   # undocumented, declared
    _, findings = _run(spec, raw)
    assert _by(findings, "codes.unknown", "status_m1", "error")[0].affected_rows == 1
    warn = _by(findings, "codes.undocumented", "status_m1", "warning")[0]
    assert warn.affected_rows == 3 and "-2: 3" in warn.detail


def test_target_rejects_undeclared_codes(spec):
    raw = _raw(spec)
    raw.loc[0, "default payment next month"] = "2"
    _, findings = _run(spec, raw)
    assert _by(findings, "codes.unknown", "default_next_month", "error")


def test_duplicate_identifier_is_an_error(spec):
    raw = _raw(spec)
    raw.loc[5, "ID"] = raw.loc[4, "ID"]
    _, findings = _run(spec, raw)
    assert _by(findings, "unique", "client_id", "error")[0].affected_rows == 2


def test_range_violations(spec):
    raw = _raw(spec)
    raw.loc[0, "AGE"] = "12"
    raw.loc[1, "PAY_AMT1"] = "-5"
    _, findings = _run(spec, raw)
    assert _by(findings, "range.min", "age", "error")
    assert _by(findings, "range.min", "paid_amt_m1", "error")


def test_negative_bills_are_info_not_errors(spec):
    raw = _raw(spec)
    raw["BILL_AMT1"] = "100"
    raw.loc[[0, 1], "BILL_AMT1"] = "-250"
    _, findings = _run(spec, raw)
    info = _by(findings, "range.negative", "bill_amt_m1", "info")[0]
    assert info.affected_rows == 2


def test_duplicate_records_under_different_ids_are_flagged(spec):
    raw = _raw(spec)
    clone = raw.iloc[[0]].copy()
    clone["ID"] = "999999"
    raw = pd.concat([raw, clone], ignore_index=True)
    _, findings = _run(spec, raw)
    assert _by(findings, "duplicates.records", severity="warning")[0].affected_rows >= 2


def test_row_count_mismatch_with_physical_file_is_an_error(spec):
    raw = _raw(spec)
    typed, _ = coerce_types(raw, spec)
    findings = validate(typed, spec, source_rows=len(raw) + 1)
    assert _by(findings, "rows.read", severity="error")


def test_target_rate_reported(spec):
    typed, findings = _run(spec, _raw(spec))
    rate = _by(findings, "target.rate")[0]
    assert rate.affected_rows == int(typed["default_next_month"].sum())
